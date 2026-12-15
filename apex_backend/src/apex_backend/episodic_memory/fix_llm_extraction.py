"""Fix for LLM extraction issues.

This script will help identify and fix problems with LLM extraction
that prevent persona facts from being properly stored.
"""

import json
import re
from typing import Dict, Any, Optional

def extract_json_from_text(text: str) -> Optional[Dict[str, Any]]:
    """
    Improved JSON extraction from LLM responses.

    This function tries multiple strategies to extract valid JSON from
    LLM responses that may not strictly follow the format requirements.
    """
    if not text:
        return None

    # Strategy 1: Try direct JSON parse
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # Strategy 2: Extract JSON from code blocks
    try:
        # Look for ```json or ```JSON blocks
        json_match = re.search(r'```(?:json|JSON)?\s*(.*?)\s*```', text, re.DOTALL)
        if json_match:
            json_content = json_match.group(1).strip()
            data = json.loads(json_content)
            if isinstance(data, dict):
                return data
    except Exception:
        pass

    # Strategy 3: Extract JSON-like content from text
    try:
        # Look for { ... } patterns
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            json_str = json_match.group(0)
            # Clean up the JSON string
            json_str = json_str.strip()
            # Remove trailing commas and other common issues
            json_str = re.sub(r',\s*([}\]]))', r'\1', json_str)
            json_str = re.sub(r'([{,]\s*)(\w+)(\s*:)', r'\1"\2"\3', json_str)
            data = json.loads(json_str)
            if isinstance(data, dict):
                return data
    except Exception:
        pass

    # Strategy 4: Try to parse as YAML-like and convert to JSON
    try:
        # Simple YAML to JSON conversion for basic cases
        lines = text.split('\n')
        json_lines = []
        in_json = False
        for line in lines:
            line = line.strip()
            if line.startswith('{'):
                in_json = True
            if in_json:
                json_lines.append(line)
            if line.endswith('}'):
                in_json = False
                break

        if json_lines:
            json_str = ' '.join(json_lines)
            json_str = re.sub(r',\s*([}\]]))', r'\1', json_str)
            json_str = re.sub(r'([{,]\s*)(\w+)(\s*:)', r'\1"\2"\3', json_str)
            data = json.loads(json_str)
            if isinstance(data, dict):
                return data
    except Exception:
        pass

    return None

def validate_extraction_result(data: Dict[str, Any]) -> bool:
    """
    Validate that the extraction result has the correct structure.

    Args:
        data: The extracted data to validate

    Returns:
        True if the data is valid, False otherwise
    """
    if not isinstance(data, dict):
        return False

    # Check required fields
    if "profile_facts" not in data:
        return False

    if not isinstance(data["profile_facts"], list):
        return False

    # Validate profile_facts structure
    for fact in data["profile_facts"]:
        if not isinstance(fact, dict):
            return False
        if "key" not in fact or "value" not in fact or "category" not in fact:
            return False
        if not isinstance(fact["key"], str) or not isinstance(fact["value"], str):
            return False

    # Check optional fields
    if "episodic_summary" in data and data["episodic_summary"] is not None:
        if not isinstance(data["episodic_summary"], str):
            return False

    if "topic" in data and data["topic"] is not None:
        if not isinstance(data["topic"], str):
            return False

    return True

def fix_extraction_result(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fix common issues in extraction results.

    Args:
        data: The extraction result to fix

    Returns:
        Fixed extraction result
    """
    if not data:
        return {}

    # Ensure profile_facts is a list
    if "profile_facts" not in data:
        data["profile_facts"] = []
    elif not isinstance(data["profile_facts"], list):
        data["profile_facts"] = []

    # Fix profile_facts structure
    fixed_facts = []
    for fact in data["profile_facts"]:
        if isinstance(fact, dict):
            # Ensure all required fields exist
            fixed_fact = {
                "key": fact.get("key", ""),
                "value": fact.get("value", ""),
                "category": fact.get("category", "other")
            }
            fixed_facts.append(fixed_fact)
        elif isinstance(fact, str):
            # Try to parse as JSON string
            try:
                parsed = json.loads(fact)
                if isinstance(parsed, dict):
                    fixed_fact = {
                        "key": parsed.get("key", ""),
                        "value": parsed.get("value", ""),
                        "category": parsed.get("category", "other")
                    }
                    fixed_facts.append(fixed_fact)
            except Exception:
                pass

    data["profile_facts"] = fixed_facts

    # Ensure episodic_summary and topic are strings or None
    if "episodic_summary" in data:
        if data["episodic_summary"] is not None and not isinstance(data["episodic_summary"], str):
            data["episodic_summary"] = str(data["episodic_summary"])

    if "topic" in data:
        if data["topic"] is not None and not isinstance(data["topic"], str):
            data["topic"] = str(data["topic"])

    return data

# Test the functions
if __name__ == "__main__":
    # Test case 1: Valid JSON
    test1 = '{"profile_facts": [{"key": "name", "value": "John", "category": "personal_details"}], "episodic_summary": "User introduced themselves", "topic": "introduction"}'
    result1 = extract_json_from_text(test1)
    print("Test 1 (valid JSON):", "PASS" if result1 else "FAIL")

    # Test case 2: JSON in code block
    test2 = """Here's the extraction:
    ```json
    {
        "profile_facts": [
            {"key": "name", "value": "Alice", "category": "personal_details"}
        ],
        "episodic_summary": "User introduced themselves",
        "topic": "introduction"
    }
    ```"""
    result2 = extract_json_from_text(test2)
    print("Test 2 (JSON in code block):", "PASS" if result2 else "FAIL")

    # Test case 3: JSON with narrative
    test3 = """The user provided information about themselves. Here are the facts:
    {
        "profile_facts": [
            {"key": "name", "value": "Bob", "category": "personal_details"}
        ],
        "episodic_summary": "User shared their name",
        "topic": "introduction"
    }
    This is the end of the extraction."""
    result3 = extract_json_from_text(test3)
    print("Test 3 (JSON with narrative):", "PASS" if result3 else "FAIL")

    # Test case 4: Invalid JSON
    test4 = """The user said their name is John but I couldn't extract it properly."""
    result4 = extract_json_from_text(test4)
    print("Test 4 (invalid JSON):", "PASS" if not result4 else "FAIL")

    # Test validation
    valid_data = {
        "profile_facts": [
            {"key": "name", "value": "Test", "category": "personal_details"}
        ],
        "episodic_summary": "Test summary",
        "topic": "test"
    }
    print("Validation test:", "PASS" if validate_extraction_result(valid_data) else "FAIL")

    # Test fixing
    broken_data = {
        "profile_facts": [
            {"key": "name", "value": "Test", "category": "personal_details"},
            "invalid fact",
            {"key": "age", "value": 30}  # Missing category
        ],
        "episodic_summary": 123,  # Should be string
        "topic": None
    }
    fixed_data = fix_extraction_result(broken_data)
    print("Fix test:", "PASS" if validate_extraction_result(fixed_data) else "FAIL")