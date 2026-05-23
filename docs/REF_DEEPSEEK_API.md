# DeepSeek API — Référence

> Source: https://api-docs.deepseek.com
> Récupéré le 2026-05-22

## Modèles utilisés
| Modèle | Usage |
|---|---|
| `deepseek-v4-flash` | Rapide, économique (utilisé par le bot) |
| `deepseek-v4-pro` | Plus puissant, plus lent |

## Base URL
- **OpenAI Format:** `https://api.deepseek.com`
- **Anthropic Format:** `https://api.deepseek.com`

## Authentification
```python
from openai import OpenAI
client = OpenAI(
    base_url="https://api.deepseek.com/v1",
    api_key="sk-..."
)
```

## Dans notre implémentation
```python
a = AIAgent(
    model='deepseek-v4-flash',
    provider='deepseek',
    base_url='https://api.deepseek.com/v1',
    api_key=os.getenv('DEEPSEEK_API_KEY'),
    reasoning_config={'effort': 'minimal'}  # Économise les tokens
)
```

## Pricing (par 1M tokens)
- deepseek-v4-flash: Input $0.14 / Output $0.28
- deepseek-v4-pro: Input $0.55 / Output $2.19

## Rate Limits
- Voir https://api-docs.deepseek.com/quick_start/rate_limit

## Features
- Thinking Mode (reasoning)
- Multi-round Conversation
- Tool Calls (function calling)
- JSON Output
- Context Caching
- FIM Completion (Beta)
- Chat Prefix Completion (Beta)
