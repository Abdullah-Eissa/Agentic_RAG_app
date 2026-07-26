<<<<<<< HEAD
from pydantic import BaseModel
from typing import Optional

class PushRequest(BaseModel):
    do_reset: Optional[int] = 0
    search_threshold: Optional[float] = 0.5

class SearchRequest(BaseModel):
    text: str
    prefetch_limit: Optional[int] = 20
    rrf_limit: Optional[int] = 5
    context_aware_answer: Optional[int] = 0
    clear_chat_history: Optional[int] = 0
    cache_do_reset: Optional[int] = 0
=======
from pydantic import BaseModel
from typing import Optional

class PushRequest(BaseModel):
    do_reset: Optional[int] = 0
    search_threshold: Optional[float] = 0.5

class SearchRequest(BaseModel):
    text: str
    prefetch_limit: Optional[int] = 20
    rrf_limit: Optional[int] = 5
    context_aware_answer: Optional[int] = 0
    clear_chat_history: Optional[int] = 0
    cache_do_reset: Optional[int] = 0
>>>>>>> main
    