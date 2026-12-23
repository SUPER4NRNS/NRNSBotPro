"""Compatibility module: the retired Coze integration has been replaced by FastGPT."""

from .fastgpt import call_fastgpt_api_async, reset_fastgpt_session

__all__ = ["call_fastgpt_api_async", "reset_fastgpt_session"]
