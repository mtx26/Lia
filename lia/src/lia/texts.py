"""What Lia says itself, in the person's language: why it cannot answer or finish. Home
Assistant reads it aloud. The model's instructions (``LIA_SYSTEM_PROMPT``), what the model reads
from the tools and what the services say are not here: the model answers in the person's
language, the services write their own replies.

A message gives Assist's language (``fr``, ``en-US``…): Lia speaks it when it has texts in it,
else English, as Home Assistant does. A message without one (an integration that does not send
it yet) gets French, Lia's only language before."""

DEFAULT = "fr"
"""No language given: Lia's texts as before it knew the language."""
FALLBACK = "en"
"""A language without texts here."""

TEXTS: dict[str, dict[str, str]] = {
    "fr": {
        "unavailable": (
            "Je ne peux pas traiter la demande pour l'instant : {reason}. {done} ; "
            "réessayez dans un moment."
        ),
        "partly_done": "Une partie de la demande a déjà été faite",
        "nothing_changed": "Rien n'a été modifié",
        "not_finished": "Je n'ai pas pu terminer : {reason}.",
        "no_key": "clé de l'API Claude absente",
        "denied": "accès à l'API Claude refusé (clé)",
        "no_credit": "crédit ou plafond de l'API Claude épuisé",
        "rate_limited": "quota LLM atteint",
        "llm_error": "erreur LLM {status}",
        "unreachable": "LLM injoignable",
        "refused": "demande refusée par le modèle",
        "out_of_time": "je manque de temps pour finir",
        "too_late": (
            "Je manque de temps : je ne sais pas si la dernière action a abouti, vérifiez."
        ),
        "truncated": "réponse du modèle tronquée",
        "no_answer": "le modèle n'a pas formulé de réponse",
    },
    "en": {
        "unavailable": (
            "I can't handle the request right now: {reason}. {done}; try again in a moment."
        ),
        "partly_done": "Part of the request was already done",
        "nothing_changed": "Nothing was changed",
        "not_finished": "I couldn't finish: {reason}.",
        "no_key": "the Claude API key is missing",
        "denied": "access to the Claude API refused (key)",
        "no_credit": "the Claude API credit or spending limit is used up",
        "rate_limited": "LLM rate limit reached",
        "llm_error": "LLM error {status}",
        "unreachable": "LLM unreachable",
        "refused": "request declined by the model",
        "out_of_time": "I'm running out of time to finish",
        "too_late": "I'm out of time: I don't know whether the last action went through, check.",
        "truncated": "the model's answer was cut off",
        "no_answer": "the model gave no answer",
    },
}


def language(tag: str | None) -> str:
    """The language of Lia's texts for Assist's ``tag``: its first part (``en`` of
    ``en-US``)."""
    if tag is None:
        return DEFAULT
    first = tag.split("-")[0].lower()
    return first if first in TEXTS else FALLBACK


def say(language: str, key: str, **values: object) -> str:
    """The text ``key`` in ``language`` (one of ``TEXTS``), with its ``values``."""
    return TEXTS[language][key].format(**values)
