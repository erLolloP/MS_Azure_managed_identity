import logging
import os
from pathlib import Path
#Deploy 13:55
import azure.functions as func
from openai import AzureOpenAI

from utils import (
    SYSTEM_PROMPT,
    add_cors_headers,
    build_error_response,
    build_success_response,
    check_origin,
    parse_request,
)

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def _get_ai_client() -> tuple[AzureOpenAI, str]:
    """
    Legge le variabili d'ambiente e restituisce il client Azure AI e il nome del modello.

    Supporta sia API Key (legacy) sia Managed Identity (DefaultAzureCredential).
    Se AZURE_AI_FOUNDRY_KEY è assente o vuota, usa automaticamente Managed Identity.
    """
    endpoint = os.environ.get("AZURE_AI_FOUNDRY_ENDPOINT", "")
    model    = os.environ.get("AI_FOUNDRY_MODEL_NAME", "")
    api_key  = os.environ.get("AZURE_AI_FOUNDRY_KEY", "")  # opzionale

    missing = []
    if not endpoint:
        missing.append("AZURE_AI_FOUNDRY_ENDPOINT")
    if not model:
        missing.append("AI_FOUNDRY_MODEL_NAME")
    if missing:
        raise EnvironmentError(f"Variabili d'ambiente mancanti: {', '.join(missing)}")

    if api_key:
        # Legacy: autenticazione con API Key
        logging.info("Autenticazione AI: API Key")
        client = AzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version="2024-12-01-preview",
        )
    else:
        # Managed Identity
        logging.info("Autenticazione AI: Managed Identity (DefaultAzureCredential)")
        try:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider
        except ImportError:
            raise EnvironmentError(
                "AZURE_AI_FOUNDRY_KEY non configurata e azure-identity non installato. "
                "Aggiungi azure-identity a requirements.txt oppure imposta AZURE_AI_FOUNDRY_KEY."
            )
        token_provider = get_bearer_token_provider(
            DefaultAzureCredential(),
            "https://cognitiveservices.azure.com/.default"
        )
        client = AzureOpenAI(
            azure_endpoint=endpoint,
            azure_ad_token_provider=token_provider,
            api_version="2024-12-01-preview",
        )

    return client, model


def ask_ai(user_text: str) -> tuple[str, str]:
    """
    Invia la domanda dell'utente al modello Azure AI e restituisce la risposta.

    Returns:
        Tupla (ai_response: str, model_name: str).

    Raises:
        EnvironmentError: Se mancano variabili d'ambiente.
        RuntimeError: Se la chiamata al modello fallisce.
    """
    client, model = _get_ai_client()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]
    logging.info("Invio richiesta ad Azure AI...")
    try:
        response = client.chat.completions.create(
            messages=messages,
            model=model,
            temperature=0.1,
            max_tokens=800,
        )
    except Exception as exc:
        raise RuntimeError(f"Chiamata al modello fallita: {exc}") from exc

    ai_response = response.choices[0].message.content
    logging.info(f"Risposta ricevuta: {len(ai_response)} caratteri")
    return ai_response, model


@app.route(route="ui", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def serve_ui(req: func.HttpRequest) -> func.HttpResponse:
    """Serve il frontend HTML. L'URL dell'API non è mai esposto al client."""
    html_path = Path(__file__).parent / "index.html"
    try:
        html = html_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return func.HttpResponse("Frontend non trovato.", status_code=404)
    return func.HttpResponse(html, mimetype="text/html", status_code=200)


@app.route(route="ask_filters", methods=["POST", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def ask_filters(req: func.HttpRequest) -> func.HttpResponse:
    """
    Riceve una domanda dell'utente e risponde con le istruzioni per impostare
    i filtri sulla piattaforma
    Accetta richieste solo dagli origin definiti nella variabile d'ambiente ALLOWED_ORIGINS.
    """
    logging.info(f"Richiesta ricevuta su /ask_filters [{req.method}]")

    # 1. Verifica origine
    origin = check_origin(req)
    if not origin:
        logging.warning(f"Origin non autorizzato: {req.headers.get('Origin', 'assente')}")
        return build_error_response("Origine non autorizzata.", status_code=403)

    # 2. Preflight CORS (OPTIONS) — risponde subito senza chiamare l'AI
    if req.method == "OPTIONS":
        return add_cors_headers(func.HttpResponse(status_code=204), origin)

    # 3. Parsing e validazione input
    try:
        user_text = parse_request(req)
    except ValueError as exc:
        return add_cors_headers(build_error_response(str(exc), status_code=400), origin)

    # 4. Chiamata al modello AI
    try:
        ai_response, model_name = ask_ai(user_text)
    except EnvironmentError as exc:
        logging.error(str(exc))
        return add_cors_headers(build_error_response(str(exc), status_code=500), origin)
    except RuntimeError as exc:
        logging.error(str(exc))
        return add_cors_headers(
            build_error_response(f"Errore nel processamento: {exc}", status_code=500), origin
        )

    # 5. Risposta al frontend
    return add_cors_headers(build_success_response(ai_response, model_name), origin)