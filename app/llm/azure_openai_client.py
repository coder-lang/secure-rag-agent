from openai import AzureOpenAI

from app.config import settings
from app.observability.llm_tracer import LLMTracer


class AzureOpenAIClient:
    """Handles Azure OpenAI chat completion requests."""

    def __init__(self):

        if not settings.AZURE_OPENAI_API_KEY:
            raise ValueError(
                "AZURE_OPENAI_API_KEY is required"
            )

        if not settings.AZURE_OPENAI_ENDPOINT:
            raise ValueError(
                "AZURE_OPENAI_ENDPOINT is required"
            )

        if not settings.AZURE_OPENAI_API_VERSION:
            raise ValueError(
                "AZURE_OPENAI_API_VERSION is required"
            )

        if not settings.AZURE_OPENAI_DEPLOYMENT:
            raise ValueError(
                "AZURE_OPENAI_DEPLOYMENT is required"
            )

        self.client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.AZURE_OPENAI_API_VERSION,
            timeout=60.0,
            max_retries=2
        )

        self.deployment_name = (
            settings.AZURE_OPENAI_DEPLOYMENT
        )
        self.tracer = LLMTracer()

    def generate_answer(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1000
    ) -> dict:
        """Generate an answer using Azure OpenAI."""

        if not user_prompt.strip():
            raise ValueError(
                "User prompt cannot be empty"
            )

        if max_tokens <= 0:
            raise ValueError(
                "max_tokens must be positive"
            )

        if not 0.0 <= temperature <= 2.0:
            raise ValueError(
                "temperature must be between 0 and 2"
            )

        with self.tracer.trace_generation(self.deployment_name) as span:
            response = self.client.chat.completions.create(
                model=self.deployment_name,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt
                    },
                    {
                        "role": "user",
                        "content": user_prompt
                    }
                ],
                temperature=temperature,
                max_tokens=max_tokens
            )
            if response.usage:
                self.tracer.record_usage(
                    span,
                    response.usage.prompt_tokens,
                    response.usage.completion_tokens,
                    response.usage.total_tokens,
                )

        answer = response.choices[0].message.content

        usage = response.usage

        return {
            "answer": answer,
            "model": response.model,
            "deployment": self.deployment_name,
            "usage": {
                "prompt_tokens": (
                    usage.prompt_tokens if usage else 0
                ),
                "completion_tokens": (
                    usage.completion_tokens if usage else 0
                ),
                "total_tokens": (
                    usage.total_tokens if usage else 0
                )
            }
        }