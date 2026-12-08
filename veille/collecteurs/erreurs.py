"""Erreurs attendues pendant la collecte d'une source."""


class ErreurCollecte(Exception):
    """Échec propre à une source, éventuellement associé à un code HTTP."""

    def __init__(self, message: str, http: int | None = None):
        super().__init__(message)
        self.http = http
