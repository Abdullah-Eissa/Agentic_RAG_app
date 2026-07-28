from .BaseController import BaseController
from models.db_schemes import Project, DataChunk
from models.db_schemes import ChatHistory
from models.ChatHistoryModel import ChatHistoryModel
from stores.llm.LLMEnums import DocumentTypeEnum
from typing import List
import json
from qdrant_client import models
from fastembed import SparseTextEmbedding
from .agents import GetCrews


class NLPController(BaseController):

    def __init__(self, vectordb_client, generation_client, 
                 embedding_client, template_parser):
        super().__init__()

        self.vectordb_client = vectordb_client
        self.generation_client = generation_client
        self.embedding_client = embedding_client
        self.template_parser = template_parser
        self.bm25_model = SparseTextEmbedding(model_name="Qdrant/bm25")
        self.get_crews = GetCrews()

    def create_collection_name(self, project_id: int):
        return f"collection_{project_id}".strip()
    
    def reset_vector_db_collection(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        return self.vectordb_client.delete_collection(collection_name=collection_name)
    
    def get_vector_db_collection_info(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        collection_info = self.vectordb_client.get_collection_info(collection_name=collection_name)

        return json.loads(
            json.dumps(collection_info, default=lambda x: x.__dict__)
        )
        
    def get_sparse_vector(self, chunk_text: str):
        sparse_vector = list(self.bm25_model.embed([chunk_text]))[0]
        indices = sparse_vector.indices.tolist()
        values = sparse_vector.values.tolist()
        
        return models.SparseVector(indices=indices, values=values)
    
    def index_into_vector_db(self, project: Project, chunks: List[DataChunk],
                                   do_reset: bool = False, threshold: float=0.5):
        # Get collection name
        collection_name = self.create_collection_name(project_id=project.project_id)
        
        # Create collection if not exists
        _ = self.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=self.embedding_client.embedding_size,
            do_reset=do_reset
        )

        # Insert unique chunks
        chunks_ids = []
        
        for chunk in chunks:
            chunk_id = chunk.chunk_id
            chunk_text = chunk.chunk_text
            chunk_metadata = chunk.chunk_metadata
            dense_vector = self.embedding_client.embed_text(text=chunk_text, 
                                                      document_type=DocumentTypeEnum.DOCUMENT.value)
            
            sparse_vector = self.get_sparse_vector(chunk_text=chunk_text)
            
            
            result = self.vectordb_client.dense_search(
                collection_name=collection_name,
                vector=dense_vector,
                limit=1,
                threshold=threshold
            )
            
            if result:
                continue
            
            if result == False:
                return False, 0, []
            
            is_inserted = self.vectordb_client.insert_one(
                collection_name=collection_name, 
                text=chunk_text,
                dense_vector=dense_vector,
                sparse_vector=sparse_vector,
                metadata=chunk_metadata,
                record_id=chunk_id
            )
            if is_inserted:
                chunks_ids.append(chunk_id)
        
        inserted_items_count = len(chunks_ids)
        
        return True, inserted_items_count, chunks_ids
    

    def search_vector_db_collection(self, project: Project, query: str, prefetch_limit: int=20, rrf_limit: int=5, threshold: float=0.0):

        # Get collection name
        collection_name = self.create_collection_name(project_id=project.project_id)
        
        # Check if the collection existed or not
        if not self.vectordb_client.is_collection_existed(collection_name=collection_name):
            return False
        
        # Get dense embedding and sparse embedding 
        dense_vector = self.embedding_client.embed_text(
            text=query, 
            document_type=DocumentTypeEnum.QUERY.value
        )
        
        sparse_vector = self.get_sparse_vector(chunk_text=query)
        # RRF search
        results = self.vectordb_client.rrf_search(
            collection_name=collection_name,
            query_dense_vector=dense_vector,
            query_sparse_vector=sparse_vector,
            prefetch_limit=prefetch_limit,
            rrf_limit=rrf_limit,
            threshold=threshold
        )

        if not results:
            return False

        return results
    
    
    def search_cache_collection(self, project: Project, query: str, prefetch_limit: int=20, rrf_limit: int=5,
                                threshold: float=0.6, cache_do_reset: bool = False):
        
        cache_collection_name = self.create_collection_name(project_id=f'cache_{project.project_id}')
        
        self.vectordb_client.create_collection(
            collection_name=cache_collection_name,
            embedding_size=self.embedding_client.embedding_size,
            do_reset=cache_do_reset
        )
        
        dense_vector = self.embedding_client.embed_text(
            text=query, 
            document_type=DocumentTypeEnum.QUERY.value
        )
        
        sparse_vector = self.get_sparse_vector(chunk_text=query)

        # RRF search
        results = self.vectordb_client.rrf_search(
            collection_name=cache_collection_name,
            query_dense_vector=dense_vector,
            query_sparse_vector=sparse_vector,
            prefetch_limit=prefetch_limit,
            rrf_limit=rrf_limit,
            threshold=threshold
        )

        if not results:
            return False
        
        return results
    

                
    async def get_chunks(self, project: Project, sub_query: str, conversation_history: List, prefetch_limit: int = 20, rrf_limit: int = 5,
                         threshold: float = 0.6, verification_agent_score: float=1.0):
        
        data_source_crew = self.get_crews.data_source_crew()
        getting_chunks_crew = self.get_crews.getting_chunks_crew()
        verification_crew = self.get_crews.getting_verification_crew()
        
        retrieved_documents = self.search_vector_db_collection(
            project=project,
            query=sub_query,
            prefetch_limit=prefetch_limit,
            rrf_limit=rrf_limit,
            threshold=threshold
        )
        # print(f'\nfrom getchunks() the retrieved_documents: {retrieved_documents}\n\n')
        if retrieved_documents:
            database_text_chunks = [doc.text for doc in retrieved_documents]
        else:
            database_text_chunks = []
            
        print(f'\ndatabase_text_chunks: {database_text_chunks}\n\n')
    
        data_source_crew_result = await data_source_crew.akickoff(inputs={
                "query": sub_query,
                "chunks": database_text_chunks,
                "chat_history": conversation_history
            })
        
        data_source = data_source_crew_result.pydantic.data_source
        
        final_chunks = None
        if data_source == 1:
            final_chunks = database_text_chunks
            
        # elif data_source == 4:
        #     final_chunks = conversation_history
        
        else: # web search
            getting_chunks_crew_result = await getting_chunks_crew.akickoff(inputs={
                "query": sub_query
            })
            
            new_text_chunks = getting_chunks_crew_result.pydantic.chunks
            
            if data_source == 2:
                final_chunks = new_text_chunks
            
            else:
                database_text_chunks.extend(new_text_chunks)
                final_chunks = database_text_chunks
        
        # verification_crew_results = await verification_crew.akickoff(inputs={
        #     "query": sub_query,
        #     "chunks": final_chunks
        # })
        
        # verification_output = verification_crew_results.json_dict['reranked_output']
        # print(f'\n data source: {data_source}\n\n')
        
        # filtered_chunks = [di['chunk'] for di in verification_output if di['score'] >= verification_agent_score]
        # print(f'\nfiltered_chunks: {filtered_chunks}\n\n')
        # return filtered_chunks, data_source
        return final_chunks, data_source
        
    
    async def answer_rag_question(self, project: Project, query: str, previous_chat_history: List[ChatHistory], prefetch_limit: int = 20, rrf_limit: int = 5,
                            threshold: float=0.5, verification_agent_score: float=3.0, cache_do_reset: bool = False, agents_on: int = 0):
        """ If agent on is 1 then use agents else don't use them"""
        
        answer, full_prompt, chat_history, documents, answer_source, sub_queries, data_sources = None, None, None, None, None, None, None
        
        cache_retrieval_result = self.search_cache_collection(
                project=project,
                query=query,
                prefetch_limit=prefetch_limit,
                rrf_limit=1,
                threshold=threshold,
                cache_do_reset=cache_do_reset
            )
        # cache
        if cache_retrieval_result and len(cache_retrieval_result) > 0:
            system_prompt = self.template_parser.get(
                group='rag',
                key='system_prompt',
            )
            
            footer_prompt = self.template_parser.get(
                group='rag', key='footer_prompt',
                vars={'query': query}
            )
            
            chat_history = [
                self.generation_client.construct_prompt(
                    prompt=system_prompt,
                    role=self.generation_client.enums.SYSTEM.value
                )
            ]
            
            full_prompt = '\n\n'.join([footer_prompt])
            
            documents = ''
            answer = cache_retrieval_result[0].metadata.get('response')
            answer_source = "cache"
        
        else: # not  cache
            conversation_history = ChatHistoryModel.get_conversation_history(
                    previous_chat_history=previous_chat_history,
                    generation_client=self.generation_client
                )
            
            router_crew = self.get_crews.router_crew()
            
            router_crew_result = await router_crew.akickoff(inputs={
                "query": query,
                "chat_history": conversation_history
            })
            
            router_crew_result = router_crew_result.pydantic.check_rag_needed
            
            if router_crew_result == 1: # talker
                system_prompt = self.template_parser.get(
                    group='rag',
                    key='system_prompt',
                )
                chat_history = [
                    self.generation_client.construct_prompt(
                        prompt=system_prompt,
                        role=self.generation_client.enums.SYSTEM.value
                    )
                ]
                
                if conversation_history:
                    chat_history.extend(conversation_history)
                
                footer_prompt = self.template_parser.get(
                    group='rag', key='footer_prompt',
                    vars={'query': query}
                )
                
                full_prompt = footer_prompt
                
            
            else: # reasoner
                    
                retrieved_documents = self.search_vector_db_collection(
                                project=project,
                                query=query,
                                prefetch_limit=prefetch_limit,
                                rrf_limit=rrf_limit,
                                threshold=threshold
                            )
                        
                query_planning_crew = self.get_crews.query_planning_crew()
                query_planning_crew_result = await query_planning_crew.akickoff(inputs={
                        "query": query,
                        "chunks": str(retrieved_documents)
                    })
                    
                sub_queries = query_planning_crew_result.pydantic.subtasks
                data_sources, retrieved_documents = [], []
                    # if condition on agents
                    
                if agents_on:
                    for sub_query in sub_queries:
                        chunks, data_source = await self.get_chunks(
                                        project=project,
                                        sub_query=sub_query,
                                        prefetch_limit=prefetch_limit,
                                        rrf_limit=rrf_limit,
                                        threshold=threshold,
                                        verification_agent_score=verification_agent_score,
                                        conversation_history=conversation_history
                                    )
                        if not chunks or len(chunks) == 0:
                            data_sources.append(data_source)
                            retrieved_documents.extend(chunks)
                
                else:
                    data_sources = 1
                    for sub_query in sub_queries:
                        chunks = self.search_vector_db_collection(
                            project=project,
                            query=sub_query,
                            prefetch_limit=prefetch_limit,
                            rrf_limit=rrf_limit,
                            threshold=threshold
                        )
                    
                        if not chunks or len(chunks) == 0:
                            data_sources.append(data_source)
                            retrieved_documents.extend(chunks)
                
                
                # reasoner part
                system_prompt = self.template_parser.get(
                    group='rag',
                    key='system_prompt',
                )
                
                document_prompts = '\n'.join([
                        self.template_parser.get(
                            group='rag',
                            key='document_prompt',
                            vars={
                                'doc_num': idx + 1,
                                'chunk_text': self.generation_client.process_text(doc)
                            }
                        )
                        for idx, doc in enumerate(retrieved_documents)
                    ])
                
                documents = [f'Document: {idx+1}\n{doc}\n\n' for idx, doc in enumerate(retrieved_documents)]
                
                footer_prompt = self.template_parser.get(
                    group='rag', key='footer_prompt',
                    vars={'query': query}
                )
                
                chat_history = [
                    self.generation_client.construct_prompt(
                        prompt=system_prompt,
                        role=self.generation_client.enums.SYSTEM.value
                    )
                ]
                
                if conversation_history:
                    chat_history.extend(conversation_history)
                
                full_prompt = '\n\n'.join([document_prompts, footer_prompt])
                
                
            ## =======
                
            answer = self.generation_client.generate_text(
                prompt=full_prompt,
                chat_history=chat_history
            )
            
            answer_source = 'API_Call'

            data_source_dict = {
                    1: 'Database chunks',
                    2: 'Web search chunks',
                    3: 'Both database and web search chunks'
                }
            router_dict = {
                    1: 'Talker',
                    2: 'Reasoner',
                }
            
            router_crew_result_map = router_dict[router_crew_result]
            print(f'\nrouter_crew_result_map: {router_crew_result_map}\n')
                
            if data_sources is not None:
                data_sources = [data_source_dict[el] for el in data_sources]
            else:
                data_sources = 'Talker'
                # if the query vector doesn't exists in the cache, add the vector to the cache with the response
            cache_collection_name = self.create_collection_name(project_id='cache_' + str(project.project_id))
                
            dense_vector = self.embedding_client.embed_text(
                    text=query,
                    document_type=DocumentTypeEnum.QUERY.value
                )
                
            sparse_vector = self.get_sparse_vector(chunk_text=query)
                
            self.vectordb_client.insert_one(collection_name=cache_collection_name,
                                                text=query,
                                                dense_vector=dense_vector,
                                                sparse_vector=sparse_vector,
                                                metadata={'response': answer}
                                                )
            
        
        return answer, full_prompt, chat_history, documents, answer_source, sub_queries, data_sources