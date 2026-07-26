from qdrant_client import models, QdrantClient
from ..VectorDBInterface import VectorDBInterface
from ..VectorDBEnums import DistanceMethodEnums
import logging
from typing import List, Optional, Union, Dict, Any
from models.db_schemes import RetrievedDocument
import uuid

class QdrantDBProvider(VectorDBInterface):

    def __init__(self, db_path: str, distance_method: str):

        self.client = None
        self.db_path = db_path
        self.distance_method = None

        if distance_method == DistanceMethodEnums.COSINE.value:
            self.distance_method = models.Distance.COSINE
        elif distance_method == DistanceMethodEnums.DOT.value:
            self.distance_method = models.Distance.DOT

        self.logger = logging.getLogger(__name__)

    def connect(self):
        self.client = QdrantClient(path=self.db_path)

    def disconnect(self):
        self.client = None

    def is_collection_existed(self, collection_name: str) -> bool:
        return self.client.collection_exists(collection_name=collection_name)
    
    def list_all_collections(self) -> List:
        return self.client.get_collections()
    
    def get_collection_info(self, collection_name: str) -> dict:
        return self.client.get_collection(collection_name=collection_name)
    
    def delete_collection(self, collection_name: str):
        if self.is_collection_existed(collection_name):
            return self.client.delete_collection(collection_name=collection_name)
        
    def create_collection(self, collection_name: str, 
                                embedding_size: int,
                                do_reset: bool = False):
        if do_reset:
            _ = self.delete_collection(collection_name=collection_name)
        
        if not self.is_collection_existed(collection_name):
            
            _ = self.client.create_collection(
                collection_name=collection_name,
                vectors_config={
                    "dense": models.VectorParams(
                        size=embedding_size,
                        distance=self.distance_method
                    )
                },
                sparse_vectors_config={
                    "bm25": models.SparseVectorParams(
                        modifier=models.Modifier.IDF
                    )
                }
            )

            return True
        
        return False
    
    
    def insert_one(self, collection_name: str, text: str,
                    dense_vector: list, sparse_vector: Union[models.SparseVector, Dict[str, list]],
                    metadata: dict = None, record_id: str = None):
        
        if not self.is_collection_existed(collection_name):
            self.logger.error(f"Collection {collection_name} does not exist.")
            return False
        
        try:
            if record_id is None:
                record_id = str(uuid.uuid4())
                
            if isinstance(sparse_vector, dict):
                sparse_vector = models.SparseVector(
                    indices=sparse_vector["indices"],
                    values=sparse_vector["values"]
                )
                
            self.client.upsert(
                collection_name=collection_name,
                points=[
                    models.PointStruct(
                        id=record_id,
                        vector={
                          "dense": dense_vector,
                          "bm25": sparse_vector
                        },
                        payload={
                            "text": text, "metadata": metadata
                        }
                    )
                ]
            )
        except Exception as e:
            self.logger.error(f"Error while inserting batch: {e}")
            return False

        return True
    
    def insert_many(self, collection_name: str, texts: list, 
                          dense_vectors: list, sparse_vectors: list, metadata: list = None, 
                          record_ids: list = None, batch_size: int = 50):
        
        if not self.is_collection_existed(collection_name):
            self.logger.error(f"Collection {collection_name} does not exist.")
            return False
        
        if metadata is None:
            metadata = [None] * len(texts)

        if record_ids is None:
            record_ids = [str(uuid.uuid4()) for _ in range(len(texts))]

        for i in range(0, len(texts), batch_size):
            batch_end = i + batch_size

            batch_texts = texts[i:batch_end]
            batch_dense_vectors = dense_vectors[i:batch_end]
            batch_sparse_vectors = sparse_vectors[i:batch_end]
            batch_metadata = metadata[i:batch_end]
            batch_record_ids = record_ids[i:batch_end]

            points = []
            for x in range(len(batch_texts)):
                sparse_vector = batch_sparse_vectors[x]
                if isinstance(sparse_vector, dict):
                    sparse_vector = models.SparseVector(
                        indices=sparse_vector["indices"],
                        values=sparse_vector["values"]
                    )
                    
                points.append(
                    models.PointStruct(
                        id=batch_record_ids[x],
                        vector={
                            "dense": batch_dense_vectors[x],
                            "bm25": sparse_vector
                        },
                        payload={
                            "text": batch_texts[x], "metadata": batch_metadata[x]
                        }
                    )
                )
                
            try:
                self.client.upsert(
                    collection_name=collection_name,
                    points=points,
                )
            except Exception as e:
                self.logger.error(f"Error while inserting batch: {e}")
                return False

        return True
        
    
    def dense_search(self, collection_name: str, vector: list, limit: int = 5, threshold: float=0.5):
        
        if not self.is_collection_existed(collection_name):
            self.logger.error(f"Collection {collection_name} does not exist.")
            return False

        results = self.client.query_points(
            collection_name=collection_name,
            query=vector,
            using="dense",
            limit=limit,
            score_threshold=threshold
        )

        if len(results.points) == 0:
            return None
        
        return [
            RetrievedDocument(**{
                "score": result.score,
                "text": result.payload.get("text"),
                "metadata": result.payload.get("metadata")
            })
            for result in results.points
        ]
        
        
    def rrf_search(self, collection_name: str, query_dense_vector: list,
                        query_sparse_vector: Union[models.SparseVector, Dict[str, list]],
                        prefetch_limit: int = 20, rrf_limit: int = 5):
        
        """
        Executes Dense Semantic Search and BM25 Sparse Search concurrently on the server
        and merges their ranked outputs using Reciprocal Rank Fusion (RRF).
        """
        
        if not self.is_collection_existed(collection_name):
            self.logger.error(f"Collection {collection_name} does not exist.")
            return False
        
        if query_sparse_vector and isinstance(query_sparse_vector, dict):
            query_sparse_vector = models.SparseVector(
                indices=query_sparse_vector["indices"],
                values=query_sparse_vector["values"]
            )
            
        if not query_dense_vector or len(query_dense_vector) == 0 or not query_sparse_vector or len(query_sparse_vector.indices) == 0:
            return False
        
        results = self.client.query_points(
            collection_name=collection_name,
            prefetch=[
                models.Prefetch(
                    query=query_dense_vector,
                    using="dense",
                    limit=prefetch_limit # take top {prefetch_limit} matches based on semantic meaning using dense vector
                ),
                models.Prefetch(
                    query=query_sparse_vector,
                    using="bm25",
                    limit=prefetch_limit # take top {prefetch_limit} matches based on sparse vector
                )
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=rrf_limit # takes the top 20 dense and top 20 sparce and calculate their RRF and get {limit} results 
        )

        if len(results.points) == 0:
            return None
    
        return [
            RetrievedDocument(**{
                "score": result.score,
                "text": result.payload.get("text"),
                "metadata": result.payload.get("metadata")
            })
            for result in results.points
        ]