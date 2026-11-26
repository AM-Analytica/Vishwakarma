"""LLM Maya — LLM-powered design agent.

Uses the OpenAI Python SDK pointed at an OpenAI-compatible endpoint
(OpenRouter by default) to generate implementation plans from requirements.
Model, base URL, timeout, and maximum output tokens are configurable
via constructor parameters or environment variables.

Credentials are read exclusively from the OPENROUTER_API_KEY environment
variable (or a configurable env var). No credentials are stored in config
files, logs, or error messages.
"""

import os
from pathlib import Path

from openai import OpenAI
from openai import APITimeoutError, APIConnectionError, AuthenticationError, APIError

from .base import AgentResult


class LLMMayaAgent:
    """Maya — LLM-powered design agent.

    Receives a requirement, sends it to an LLM with a system prompt,
    and returns the LLM's implementation plan as an AgentResult.

    Uses the OpenAI SDK pointed at an OpenAI-compatible endpoint
    (OpenRouter by default). Makes exactly one API call per execution.

    Configuration (constructor parameter overrides env var overrides default):
        model: LLM model name. Env: VISHWAKARMA_MODEL. Default: "z-ai/glm-5.2".
        base_url: API endpoint URL. Env: VISHWAKARMA_BASE_URL.
            Default: "https://openrouter.ai/api/v1".
        timeout: Request timeout in seconds. Env: VISHWAKARMA_TIMEOUT.
            Default: 60.0.
        max_tokens: Maximum output tokens. Env: VISHWAKARMA_MAX_TOKENS.
            Default: 4096.
        api_key_env: Environment variable name for the API key.
            Default: "OPENROUTER_API_KEY".

    Credentials:
        The API key is read from the environment variable specified by
        api_key_env (default: OPENROUTER_API_KEY). If the key is missing,
        run() returns an AgentResult with success=False and a safe error
        message. No credentials are ever logged or included in error messages.

    Token Usage:
        After each run, self.last_usage holds the token usage dict
        (prompt_tokens, completion_tokens, total_tokens) or None.
        Callers can inspect this for reporting. No cost tracking is
        implemented — this is raw token counts only.
    """

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        max_tokens: int | None = None,
        api_key_env: str = "OPENROUTER_API_KEY",
    ):
        self.model = model or os.environ.get("VISHWAKARMA_MODEL", "z-ai/glm-5.2")
        self.base_url = base_url or os.environ.get(
            "VISHWAKARMA_BASE_URL", "https://openrouter.ai/api/v1"
        )
        self.timeout = timeout or float(os.environ.get("VISHWAKARMA_TIMEOUT", "60"))
        self.max_tokens = max_tokens or int(os.environ.get("VISHWAKARMA_MAX_TOKENS", "4096"))
        self._api_key_env = api_key_env
        self.last_usage: dict | None = None
        self._client = None  # Lazy — created in run() when credentials are available

        # Load system prompt from packaged file
        prompt_path = Path(__file__).parent.parent / "prompts" / "maya.md"
        self.system_prompt = prompt_path.read_text(encoding="utf-8").strip()

    def _get_client(self):
        """Create the OpenAI client lazily, only when credentials are available."""
        return OpenAI(
            base_url=self.base_url,
            api_key=os.environ.get(self._api_key_env, ""),
            timeout=self.timeout,
            max_retries=0,
        )

    def run(self, task: str, context: dict) -> AgentResult:
        """Send a requirement to the LLM and return the plan as AgentResult.

        Makes exactly one API call. On any error (missing credentials,
        timeout, API failure, empty response), returns AgentResult with
        success=False and a safe error message — no raw exception details.
        """
        self.last_usage = None

        # Check credentials before creating the client
        if not os.environ.get(self._api_key_env):
            return AgentResult(
                success=False,
                output="",
                error=f"API key not set in {self._api_key_env} environment variable",
            )

        # Create client now that we have credentials
        if self._client is None:
            self._client = self._get_client()

        try:
            completion = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": task},
                ],
                max_tokens=self.max_tokens,
            )
        except APITimeoutError:
            return AgentResult(success=False, output="", error="LLM request timed out")
        except APIConnectionError:
            return AgentResult(success=False, output="", error="LLM connection failed")
        except AuthenticationError:
            return AgentResult(success=False, output="", error="LLM authentication failed")
        except APIError:
            return AgentResult(success=False, output="", error="LLM API error")
        except Exception:
            return AgentResult(success=False, output="", error="LLM request failed unexpectedly")

        # Extract response
        if not completion.choices:
            return AgentResult(success=False, output="", error="LLM returned no choices")
        output = completion.choices[0].message.content
        if not output:
            return AgentResult(success=False, output="", error="LLM returned empty response")

        # Capture token usage if available
        if completion.usage:
            self.last_usage = {
                "prompt_tokens": completion.usage.prompt_tokens,
                "completion_tokens": completion.usage.completion_tokens,
                "total_tokens": completion.usage.total_tokens,
            }

        return AgentResult(success=True, output=output)