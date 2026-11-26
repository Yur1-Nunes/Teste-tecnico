"""Cliente Gemini. Toda chamada pede saída JSON e devolve None em caso de falha,
para que o motor caia no modo de regras (o atendimento nunca para por causa da IA)."""
import json
import logging
import os

log = logging.getLogger("llm")

_client = None
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


def disponivel() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))


def _get_client():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    return _client


def gerar_json(prompt: str, system: str) -> dict | None:
    if not disponivel():
        return None
    try:
        from google.genai import types
        resp = _get_client().models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.1,  # baixa criatividade = menos alucinação
                response_mime_type="application/json",
            ),
        )
        return json.loads(resp.text)
    except Exception as e:  # rede, cota, JSON inválido...
        log.warning("Falha no Gemini, usando fallback de regras: %s", e)
        return None
