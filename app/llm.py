import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


class ModelConfigurationError(Exception):
    pass


@lru_cache(maxsize=1)
def get_model() -> ChatOpenAI:
    model = os.getenv("LLM_MODEL")
    api_key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL")
    if not all((model, api_key, base_url)):
        raise ModelConfigurationError("请配置 LLM_MODEL、LLM_API_KEY 和 LLM_BASE_URL")

    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=15,
        max_retries=0,
        use_responses_api=False,
    )

if __name__ == "__main__":
    response = get_model().invoke("你好，请介绍一下自己")
    print(response.content)
