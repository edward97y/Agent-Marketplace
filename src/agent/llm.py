from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_core.callbacks import BaseCallbackHandler
from helpers import get_settings,get_logger
from .tools.search_tools import search_products,search_orders
from .tools.action_tools import create_order,cancel_order
from .tools.rag_tools import rag_search

settings=get_settings()

tools=[search_products,search_orders,create_order,cancel_order,rag_search]


class LLMErrorLogger(BaseCallbackHandler):
    def __init__(self,model_name:str):
        self.model_name=model_name
        self.logger=get_logger(self.__class__.__name__)

    def on_llm_error(self,error:BaseException,**kwargs):
        self.logger.warning(f"{self.model_name} failed: {error!r}")


# main model: Gemini
gemini_llm=ChatGoogleGenerativeAI(api_key=settings.GEMINI_API_KEY,
                                  model=settings.GEMINI_MODEL_NAME,reasoning_effort="minimal",
                                  max_retries=settings.GEMINI_MAX_RETRIES,
                                  timeout=settings.GEMINI_TIMEOUT_SECONDS,
                                  callbacks=[LLMErrorLogger(model_name=settings.GEMINI_MODEL_NAME)])


local_llm=ChatOllama(model=settings.LOCAL_LLM_MODEL_NAME,
                     base_url=settings.OLLAMA_BASE_URL,
                     num_ctx=settings.LOCAL_LLM_NUM_CTX,
                     reasoning=False,
                     temperature=0.3,
                     keep_alive="30m",
                     client_kwargs={"timeout":settings.LOCAL_LLM_TIMEOUT_SECONDS},
                     callbacks=[LLMErrorLogger(model_name=settings.LOCAL_LLM_MODEL_NAME)])

if settings.LOCAL_LLM_ENABLED:
    llm=gemini_llm.with_fallbacks([local_llm])
    llm_with_tools=gemini_llm.bind_tools(tools=tools).with_fallbacks([local_llm.bind_tools(tools=tools)])
else:
    llm=gemini_llm
    llm_with_tools=gemini_llm.bind_tools(tools=tools)
