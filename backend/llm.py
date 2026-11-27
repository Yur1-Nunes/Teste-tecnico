"""Cliente Gemini. Toda chamada pede saída JSON e devolve None em caso de falha,
para que o motor caia no modo de regras (o atendimento nunca para por causa da IA)."""
import json
import logging
import os
import time

log = logging.getLogger("llm")
TENTATIVAS = 3  # erros temporários (503/429) são tentados de novo antes de cair no modo de regras

_client = None
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def ativada() -> bool:
    """Liga/desliga a IA pelo .env (IA_ATIVA=false) sem apagar a chave."""
    return os.getenv("IA_ATIVA", "true").strip().lower() not in ("false", "0", "nao", "não", "off")


def disponivel() -> bool:
    return ativada() and bool(os.getenv("GEMINI_API_KEY"))


def _get_client():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    return _client


def gerar_json(prompt: str, system: str) -> dict | None:
    if not disponivel():
        return None
    from google.genai import types
    for tentativa in range(1, TENTATIVAS + 1):
        try:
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
            temporario = any(c in str(e) for c in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))
            if temporario and tentativa < TENTATIVAS:
                log.info("Gemini ocupado (tentativa %d/%d), tentando de novo…", tentativa, TENTATIVAS)
                time.sleep(1.5 * tentativa)
                continue
            log.warning("Falha no Gemini, usando o modo de regras: %s", e)
            return None
    return None
