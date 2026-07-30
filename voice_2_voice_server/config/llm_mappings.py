# LLM Configuration Mappings
# Default models for each LLM provider

# Keys must be lowercase: get_llm_model() lowercases the provider before lookup
LLM_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "kenpath": None,  # Kenpath doesn't need a model parameter
    "anthropic": "claude-sonnet-4-5-20250929",
    "grok": "grok-3-beta",
    "azurefoundry": "gpt-4o-mini",  # Azure AI Foundry OpenAI-compatible endpoint
    "sot": "CraneAILabs/swahili-gemma-1b",  # SoT Swahili Gemma (local)
    "deepseek": "deepseek-chat",
}


def get_llm_model(provider: str, model: str = None) -> str:
    """
    Get the model name for an LLM provider
    
    Args:
        provider: LLM provider name (e.g., "openai", "kenpath")
        model: Optional model override from config
    
    Returns:
        Model name to use
    """
    provider = provider.lower()
    
    if model:
        return model
    
    return LLM_DEFAULT_MODELS.get(provider, "gpt-4o-mini")

