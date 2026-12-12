from app.llm.azure_openai_client import AzureOpenAIClient
from app.rag.prompt_builder import PromptBuilder


class AnswerGenerator:
    """Generates grounded conversational RAG answers."""

    def __init__(
        self,
        llm_client: AzureOpenAIClient,
        prompt_builder: PromptBuilder
    ):
        self.llm_client = llm_client
        self.prompt_builder = prompt_builder

    def generate(
        self,
        question: str,
        context: str,
        conversation_summary: str = ""
    ) -> dict:

        if not question.strip():
            raise ValueError(
                "Question cannot be empty"
            )

        if not context.strip():
            return {
                "answer": (
                    "I could not find sufficient information "
                    "in the authorized documents."
                ),
                "model": None,
                "deployment": None,
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0
                }
            }

        system_prompt = (
            self.prompt_builder.build_system_prompt()
        )

        user_prompt = (
            self.prompt_builder.build_user_prompt(
                question=question,
                context=context,
                conversation_summary=conversation_summary
            )
        )

        return self.llm_client.generate_answer(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=1000
        )