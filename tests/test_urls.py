from __future__ import annotations

import pytest

from veille.urls import normaliser_url


@pytest.mark.parametrize(
    ("url", "attendu"),
    [
        ("http://exemple.com/article", "https://exemple.com/article"),
        ("HTTPS://Exemple.COM/", "https://exemple.com"),
        ("https://www.exemple.com/article", "https://exemple.com/article"),
        ("https://exemple.com:443/article", "https://exemple.com/article"),
        ("https://exemple.com/article#section", "https://exemple.com/article"),
        (
            "https://exemple.com/article?utm_source=lettre&utm_medium=email&b=2&a=1",
            "https://exemple.com/article?a=1&b=2",
        ),
        (
            "https://exemple.com/article?fbclid=x&gclid=y&ref=accueil&lang=fr",
            "https://exemple.com/article?lang=fr",
        ),
        ("https://news.ycombinator.com/item?id=123", "https://news.ycombinator.com/item?id=123"),
        ("https://exemple.com/Chemin/", "https://exemple.com/Chemin"),
        ("https://blog.exemple.com/article", "https://blog.exemple.com/article"),
        ("https://exemple.com/article?z=&a=deux%20mots", "https://exemple.com/article?a=deux+mots&z="),
    ],
)
def test_normaliser_url(url: str, attendu: str):
    assert normaliser_url(url) == attendu

