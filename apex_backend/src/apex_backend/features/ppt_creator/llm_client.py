"""
PPT Creator LLM client.

This module provides a dedicated LLM client for the PPT Creator feature,
separate from the main portal's LLM client to ensure isolation and security.
"""

import httpx
import json
import logging
from typing import Any, Dict, Optional
from .config import get_ppt_settings
from .errors import PptLlmUnavailableError, PptLlmBadOutputError

logger = logging.getLogger(__name__)

class PptLlmClient:
    """
    LLM client for PPT Creator with timeout, retry, and JSON mode support.

    This client is separate from the main portal's LLM client to ensure
    that PPT Creator operations don't interfere with other portal functions.
    """

    def __init__(self):
        """Initialize the LLM client with settings from config."""
        self.settings = get_ppt_settings()
        self.client = httpx.AsyncClient(
            base_url=self.settings.llm_base_url,
            timeout=httpx.Timeout(self.settings.llm_timeout_s),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.llm_api_key}" if self.settings.llm_api_key else None,
            },
            follow_redirects=True,
        )

    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[dict] = None,
    ) -> dict[str, Any]:
        """
        Call the LLM chat completion endpoint.

        Args:
            messages: List of message dicts with 'role' and 'content'
            temperature: Temperature parameter (overrides default)
            top_p: Top-p parameter (overrides default)
            max_tokens: Max tokens (overrides default)
            response_format: Response format specification for JSON mode

        Returns:
            LLM response dict

        Raises:
            PptLlmUnavailableError: If LLM service is unavailable
            PptLlmBadOutputError: If response parsing fails
        """
        if not self.settings.creator_enabled:
            raise PptLlmUnavailableError("PPT Creator is disabled")

        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature if temperature is not None else self.settings.llm_temperature,
            "top_p": top_p if top_p is not None else self.settings.llm_top_p,
            "max_tokens": max_tokens if max_tokens is not None else self.settings.llm_max_tokens,
        }

        # Add response format for JSON modes
        if self.settings.llm_json_mode in ["guided_json", "json_object"]:
            payload["response_format"] = {
                "type": "json_object"
            }

        try:
            response = await self.client.post("/chat/completions", json=payload)
            response.raise_for_status()
            return response.json()

        except httpx.HTTPStatusError as e:
            error_msg = f"LLM request failed: {e.response.status_code} - {e.response.text}"
            logger.error(error_msg)
            raise PptLlmUnavailableError(error_msg)
        except httpx.RequestError as e:
            error_msg = f"LLM connection error: {str(e)}"
            logger.error(error_msg)
            raise PptLlmUnavailableError(error_msg)

    async def extract_json_from_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """
        Extract JSON from LLM response, handling various formats.

        Args:
            response: LLM response dict

        Returns:
            Extracted JSON content

        Raises:
            PptLlmBadOutputError: If JSON extraction fails
        """
        try:
            # Check for common response formats
            if "choices" in response and len(response["choices"]) > 0:
                message = response["choices"][0].get("message", {})
                content = message.get("content", "")

                # Strip <think> blocks if enabled
                if self.settings.llm_strip_think and "<think>" in content:
                    content = content.split("<think>")[0].strip()
                    content = content.split("</think>")[0].strip()

                # Try to parse as JSON
                if content.strip():
                    # Extract first JSON object if wrapped in prose
                    import re
                    json_match = re.search(r'\{.*\}', content, re.DOTALL)
                    if json_match:
                        content = json_match.group(0)

                    return json.loads(content)

            raise PptLlmBadOutputError("No valid JSON found in LLM response")

        except (json.JSONDecodeError, ValueError) as e:
            raise PptLlmBadOutputError(f"Failed to parse LLM JSON: {str(e)}")
        except Exception as e:
            raise PptLlmBadOutputError(f"Unexpected error extracting JSON: {str(e)}")

    async def call_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Call LLM with JSON output mode.

        Args:
            system_prompt: System message
            user_prompt: User message
            temperature: Temperature override
            max_tokens: Max tokens override

        Returns:
            Parsed JSON response

        Raises:
            PptLlmUnavailableError: If LLM service unavailable
            PptLlmBadOutputError: If JSON parsing fails
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        response = await self.chat_completion(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        return await self.extract_json_from_response(response)