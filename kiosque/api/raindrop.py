from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field, HttpUrl, field_validator

from ..core.config import config_dict


class RaindropTag(BaseModel):
    """Model representing a tag in a Raindrop item."""

    _id: str
    name: str


class RaindropCollection(BaseModel):
    """Model representing a collection that a Raindrop item belongs to."""

    _id: int
    name: str | None = None
    color: str | None = None
    ref: str | None = Field(None, alias="$ref")
    id: int | None = Field(None, alias="$id")
    oid: int | None = None


class RaindropItem(BaseModel):
    """Model representing a Raindrop bookmark item."""

    id_: int = Field(alias="_id")
    title: str
    excerpt: str | None = None
    note: str | None = None
    link: HttpUrl
    created: datetime
    lastUpdate: datetime
    tags: list[str] = Field(default_factory=list)
    cover: HttpUrl | None = None
    collection: RaindropCollection
    # Raindrop.io may return arbitrary item types (e.g. "audio" for Spotify
    # playlists) that are not in its documented enum. The value is not used for
    # any logic in the TUI, so accept any string rather than rejecting items
    # and breaking the whole bookmark list. Known values include: link,
    # article, image, video, document, audio.
    type: str
    user: dict[str, Any]  # Simplified; contains user information
    important: bool = False
    media: list[dict] = Field(default_factory=list)
    broken: bool = False
    creatorRef: dict | None = None

    @field_validator("cover", mode="before", json_schema_input_type=str)
    @classmethod
    def cover_validate(cls, value: str) -> str | None:
        if value == "":
            return None
        return value


class RaindropAPI:
    """API client for interacting with Raindrop.io.

    Go to https://app.raindrop.io/settings/integrations
    Create a new application and copy the test token

    """

    def __init__(self) -> None:
        raindrop_config = config_dict.get("raindrop.io", None)
        assert raindrop_config is not None, (
            "Raindrop.io configuration not found."
        )

        self.token = raindrop_config.get("token")
        self.client = httpx.Client(
            headers={"Authorization": f"Bearer {self.token}"}
        )
        self.async_client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self.token}"}
        )

    async def get_collections_async(self) -> list[dict[str, Any]]:
        response = await self.async_client.get(
            "https://api.raindrop.io/rest/v1/collections"
        )
        response.raise_for_status()
        return response.json()["items"]

    async def get_user_async(self) -> dict[str, Any]:
        response = await self.async_client.get(
            "https://api.raindrop.io/rest/v1/user"
        )
        response.raise_for_status()
        return response.json()

    async def get_tags_async(self) -> list[RaindropTag]:
        response = await self.async_client.get(
            "https://api.raindrop.io/rest/v1/tags/"
        )
        response.raise_for_status()
        return [RaindropTag(**tag) for tag in response.json()["items"]]

    async def get_items_page_async(self, page: int = 0) -> list[RaindropItem]:
        response = await self.async_client.get(
            f"https://api.raindrop.io/rest/v1/raindrops/0?page={page}"
        )
        response.raise_for_status()
        return [RaindropItem(**item) for item in response.json()["items"]]

    async def iter_item_pages_async(
        self, page: int = 0
    ) -> AsyncIterator[list[RaindropItem]]:
        """Yield the most recent page first without waiting for later pages."""
        per_page = 25
        seen = page * per_page
        while True:
            response = await self.async_client.get(
                "https://api.raindrop.io/rest/v1/raindrops/0",
                params={"page": page, "perpage": per_page, "sort": "-created"},
            )
            response.raise_for_status()
            data = response.json()
            items = data["items"]
            if not items:
                return
            yield [RaindropItem.model_validate(item) for item in items]
            seen += len(items)
            if seen >= data["count"]:
                return
            page += 1

    async def get_items_async(
        self, page: int = 0, cumul: None | list[RaindropItem] = None
    ) -> list[RaindropItem]:
        if cumul is None:
            cumul = []
        async for items in self.iter_item_pages_async(page):
            cumul.extend(items)
        return cumul

    def get_collections(self) -> list[dict[str, Any]]:
        response = self.client.get(
            "https://api.raindrop.io/rest/v1/collections"
        )
        response.raise_for_status()
        return response.json()["items"]

    def get_user(self) -> dict[str, Any]:
        response = self.client.get("https://api.raindrop.io/rest/v1/user")
        response.raise_for_status()
        return response.json()

    def get_tags(self) -> list[RaindropTag]:
        response = self.client.get("https://api.raindrop.io/rest/v1/tags/")
        response.raise_for_status()
        return [RaindropTag(**tag) for tag in response.json()["items"]]

    def get_items_page(self, page: int = 0) -> list[RaindropItem]:
        response = self.client.get(
            f"https://api.raindrop.io/rest/v1/raindrops/0?page={page}"
        )
        response.raise_for_status()
        return [RaindropItem(**item) for item in response.json()["items"]]

    async def async_retrieve(self, offset: int = 0) -> dict[str, Any]:
        """Legacy method for compatibility - returns raw JSON."""
        response = await self.async_client.get(
            f"https://api.raindrop.io/rest/v1/raindrops/0?page={offset // 30}"
        )
        response.raise_for_status()
        json_data = response.json()
        # Convert to format expected by TUI
        # (using "list" key with dict of items)
        items_dict = {str(item["_id"]): item for item in json_data["items"]}
        return {"list": items_dict, "count": json_data["count"]}

    async def async_action(self, action: str, item_id: int) -> dict[str, Any]:
        """Perform an action on a raindrop item."""
        # Actions: "remove", "archive", etc.
        if action == "archive":
            # Move to archive collection (collection ID -99 is trash)
            response = await self.async_client.put(
                f"https://api.raindrop.io/rest/v1/raindrop/{item_id}",
                json={"collection": {"$id": -99}},
            )
        else:
            # For other actions, use the generic action endpoint if available
            response = await self.async_client.delete(
                f"https://api.raindrop.io/rest/v1/raindrop/{item_id}"
            )
        response.raise_for_status()
        return response.json()

    async def replace_link_async(self, item_id: int, url: str) -> RaindropItem:
        """Change the URL in place, preserving collection and tags."""
        response = await self.async_client.put(
            f"https://api.raindrop.io/rest/v1/raindrop/{item_id}",
            json={"link": url, "title": url, "excerpt": "", "pleaseParse": {}},
        )
        response.raise_for_status()
        return RaindropItem.model_validate(response.json()["item"])

    async def update_tags_async(
        self, raindrop_id: int, tags: list[str]
    ) -> dict[str, Any]:
        """Update tags for a Raindrop item.

        Args:
            raindrop_id: The ID of the raindrop item
            tags: List of tag names (without # prefix)

        Returns:
            Updated raindrop item data
        """
        response = await self.async_client.put(
            f"https://api.raindrop.io/rest/v1/raindrop/{raindrop_id}",
            json={"tags": tags},
        )
        response.raise_for_status()
        return response.json()

    def update_tags(self, raindrop_id: int, tags: list[str]) -> dict[str, Any]:
        """Update tags for a Raindrop item (sync version).

        Args:
            raindrop_id: The ID of the raindrop item
            tags: List of tag names (without # prefix)

        Returns:
            Updated raindrop item data
        """
        response = self.client.put(
            f"https://api.raindrop.io/rest/v1/raindrop/{raindrop_id}",
            json={"tags": tags},
        )
        response.raise_for_status()
        return response.json()
