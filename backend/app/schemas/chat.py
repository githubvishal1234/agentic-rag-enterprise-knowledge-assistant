from pydantic import BaseModel, ConfigDict, Field

MAX_QUESTION = 8000  # characters


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    k: int = Field(default=4, ge=1, le=20)


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=MAX_QUESTION)
    thread_id: str | None = Field(default=None, min_length=1, max_length=100)
