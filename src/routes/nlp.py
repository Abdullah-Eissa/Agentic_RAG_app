from fastapi import FastAPI, APIRouter, status, Request
from fastapi.responses import JSONResponse
from routes.schemes.nlp import PushRequest, SearchRequest
from models.ProjectModel import ProjectModel
from models.ChatHistoryModel import ChatHistoryModel
from models.ChunkModel import ChunkModel
from models.AssetModel import AssetModel
from controllers import NLPController, DataController, ProjectController
from models import ResponseSignal
from models.db_schemes import ChatHistory
import json
import logging

logger = logging.getLogger('uvicorn.error')

nlp_router = APIRouter(
    prefix="/api/v1/nlp",
    tags=["api_v1", "nlp"],
)

@nlp_router.post("/index/push/{project_id}")
async def index_project(request: Request, project_id: str, push_request: PushRequest):
    do_reset = push_request.do_reset
    threshold = push_request.search_threshold

    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    chunk_model = await ChunkModel.create_instance(db_client=request.app.db_client)
    asset_model = await AssetModel.create_instance(db_client=request.app.db_client)
    
    project = await project_model.get_project_or_create_one(project_id=project_id)
    data_controller = DataController()
    project_controller = ProjectController()
    
    project_dir = project_controller.get_project_path(project_id=project.project_id)

    deleted_files = await data_controller.sync_assets(project_id=project.project_id, project_dir=project_dir, asset_model=asset_model)
    
    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    has_records = True
    page_no, inserted_items_count = 1, 0
    chunks_ids = []
    
    while has_records:
        # get chunks from postgres
        page_chunks = await chunk_model.get_poject_chunks(project_id=project.project_id, page_no=page_no)
        
        if len(page_chunks):
            page_no += 1
        
        if not page_chunks or len(page_chunks) == 0:
            has_records = False
            break
        
        is_inserted, items_count, page_chunks_ids = nlp_controller.index_into_vector_db(
            project=project,
            chunks=page_chunks,
            do_reset=do_reset,
            threshold=threshold
        )
        if not is_inserted:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.INSERT_INTO_VECTORDB_ERROR.value
                }
            )
        chunks_ids.extend(page_chunks_ids)
        inserted_items_count += items_count
    
    return JSONResponse(
        content={
            "signal": ResponseSignal.INSERT_INTO_VECTORDB_SUCCESS.value if inserted_items_count > 0 else ResponseSignal.ZERO_INSERTION_INTO_VECTORDB.value,
            "inserted_items_count": inserted_items_count,
            "chunks_ids": chunks_ids
        }
    )


@nlp_router.get("/index/info/{project_id}")
async def get_project_index_info(request: Request, project_id: str):
    
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)

    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    collection_info = nlp_controller.get_vector_db_collection_info(project=project)

    return JSONResponse(
        content={
            "signal": ResponseSignal.VECTORDB_COLLECTION_RETRIEVED.value,
            "collection_info": collection_info
        }
    )

@nlp_router.post("/index/search/{project_id}")
async def search_index(request: Request, project_id: str, search_request: SearchRequest):
    
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    results = nlp_controller.search_vector_db_collection(
        project=project,
        text=search_request.text,
        prefetch_limit=search_request.prefetch_limit,
        rrf_limit=search_request.rrf_limit
    )

    if not results:
        return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.VECTORDB_SEARCH_ERROR.value
                }
            )
    
    return JSONResponse(
        content={
            "signal": ResponseSignal.VECTORDB_SEARCH_SUCCESS.value,
            "results": [result.dict() for result in results]
        }
    )


@nlp_router.post("/index/answer/{project_id}")
async def answer_rag(request: Request, project_id: str, search_request: SearchRequest):
    
    chat_history_model = await ChatHistoryModel.create_instance(db_client=request.app.db_client)
    
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)

    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser,
    )

    
    full_chat_history = await chat_history_model.get_chat_history(
        project_id=project.project_id
    )
    
    if search_request.context_aware_answer:
        full_chat_history = await chat_history_model.get_chat_history(project_id=project.project_id)
    else:
        full_chat_history = None


    answer, full_prompt, chat_history, documents, answer_source, sub_queries, data_sources = await nlp_controller.answer_rag_question(
        project=project,
        query=search_request.text,
        limit=getattr(search_request, 'limit', 5),
        threshold=search_request.threshold,
        cache_do_reset=search_request.cache_do_reset,
        previous_chat_history=full_chat_history
    )
    
    if not answer:
        return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.RAG_ANSWER_ERROR.value
                }
        )
        
    chat_history_record = ChatHistory(
        chat_project_id=project.project_id,
        query=search_request.text,
        answer=answer
    )
    
    _ = await chat_history_model.insert_chat_history(
        chat_history=chat_history_record
    )
    
    if search_request.clear_chat_history:
        _ = await chat_history_model.clear_chat_history(
            project_id=project.project_id
        )
        
    full_chat_history = await chat_history_model.get_chat_history(
        project_id=project.project_id
    )
    

    full_chat_history_li = [
        {'User question': el.query,
        'Model response': el.answer}
        for el in full_chat_history
    ]
    
    return JSONResponse(
        content={
            "signal": ResponseSignal.RAG_ANSWER_SUCCESS.value,
            "sub_queries": sub_queries,
            "answer": answer,
            "answer_source": answer_source,
            "data_source": data_sources,
            "full_prompt": full_prompt,
            "Retrieved Documents": documents,
            # "chat_history": chat_history,
            "full_chat_history": full_chat_history_li
        }
    )