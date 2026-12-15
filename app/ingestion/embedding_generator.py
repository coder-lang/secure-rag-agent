from openai import AzureOpenAI

from app.config import settings
from app.observability.llm_tracer import LLMTracer


class EmbeddingGenerator:

    def __init__(
        self,
        deployment_name: str,
        dimensions: int | None = None
    ):

        self.client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.AZURE_OPENAI_API_VERSION,
            timeout=60.0,
            max_retries=2,
        )

        self.deployment_name = deployment_name
        self.dimensions = dimensions
        self.tracer = LLMTracer()

    def generate(
        self,
        texts: list[str]
    ) -> list[list[float]]:

        if not texts:
            return []

        if any(not text.strip() for text in texts):
            raise ValueError(
                "Embedding input contains empty text"
            )

        parameters = {
            "model": self.deployment_name,
            "input": texts
        }

        if self.dimensions is not None:
            parameters["dimensions"] = self.dimensions

        with self.tracer.trace_generation(
            self.deployment_name,
            name="llm.embedding",
            observation_type="embedding",
        ) as span:
            span.set_attribute("rag.embedding_input_count", len(texts))
            response = self.client.embeddings.create(
                **parameters
            )
            usage = getattr(response, "usage", None)
            if usage:
                self.tracer.record_usage(
                    span, usage.prompt_tokens, 0, usage.total_tokens
                )

        ordered = sorted(
            response.data,
            key=lambda item: item.index
        )

        return [
            item.embedding
            for item in ordered
        ]
