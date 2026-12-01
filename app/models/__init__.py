"""Importar este paquete registra los ocho modelos en Base.metadata."""

# Cada import registra un modelo; Notification es el nuevo
from app.models.base import Base
from app.models.category import Category
# Comment, y debajo el modelo de la Week 10
from app.models.comment import Comment
from app.models.notification import Notification  # el modelo nuevo
# Los de las Weeks 7 a 9
from app.models.post import Post
from app.models.refresh_token import RefreshToken
from app.models.tag import Tag, post_tags
from app.models.user import User

# Lo que exporta el paquete: Notification se suma a la lista
__all__ = [
    "Base", "Category", "Comment", "Notification", "Post", "RefreshToken", "Tag", "User",
    # La tabla puente no es un modelo, pero también se exporta
    "post_tags",
]
