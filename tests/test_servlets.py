import io
import json
from typing import Any, Optional, Tuple
from unittest.mock import AsyncMock, Mock

import aiounittest
from synapse.api.errors import SynapseError

from tchap_red_list import TchapRedListAdminServlet
from tests import create_module

ADMIN_ID = "@admin:example"
PATH_PREFIX = "/_synapse/tchap/admin/tchap_red_list"

def make_request(body: Optional[Any] = None, uri: Optional[str] = None) -> Mock:
    request = Mock()
    raw = b"" if body is None else json.dumps(body).encode("utf-8")
    request.content = io.BytesIO(raw)
    request.uri = (uri or f"{PATH_PREFIX}/@alice:example").encode("ascii")
    request.method = b"POST"
    return request


class RedListAdminServletTestCase(aiounittest.AsyncTestCase):
    user_id = "@alice:example"

    async def _make_servlet(
        self, is_admin: bool = True, user_exists: bool = True
    ) -> Tuple[TchapRedListAdminServlet, Mock]:
        _, api, _ = await create_module()

        requester = Mock()
        requester.user.to_string.return_value = ADMIN_ID
        api.get_user_by_req = AsyncMock(return_value=requester)
        api.is_user_admin = AsyncMock(return_value=is_admin)
        api.check_user_exists = AsyncMock(
            return_value=self.user_id if user_exists else None
        )

        return TchapRedListAdminServlet(api), api


    async def test_pattern_extracts_user_id(self) -> None:
        servlet, _ = await self._make_servlet()
        pattern = servlet.PATTERNS[0]

        match = pattern.match(f"{PATH_PREFIX}/{self.user_id}")
        self.assertIsNotNone(match)
        self.assertEqual(match.group("user_id"), self.user_id)

        # a sub-path should not be matched
        self.assertIsNone(pattern.match(f"{PATH_PREFIX}/{self.user_id}/extra"))

    # ---------- GET ----------

    async def test_get_not_admin(self) -> None:
        servlet, _ = await self._make_servlet(is_admin=False)

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_GET(make_request(), self.user_id)

        self.assertEqual(cm.exception.code, 403)

    async def test_get_invalid_user_id(self) -> None:
        servlet, _ = await self._make_servlet()

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_GET(make_request(), "not-a-user-id")

        self.assertEqual(cm.exception.code, 400)

    async def test_get_unknown_user(self) -> None:
        servlet, _ = await self._make_servlet(user_exists=False)

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_GET(make_request(), self.user_id)

        self.assertEqual(cm.exception.code, 404)

    async def test_get_user_not_in_list(self) -> None:
        servlet, _ = await self._make_servlet()

        code, body = await servlet.on_GET(make_request(), self.user_id)

        self.assertEqual(code, 200)
        self.assertEqual(
            body,
            {"user_id": self.user_id, "hide_profile": False, "because_expired": False},
        )

    async def test_get_user_in_list(self) -> None:
        servlet, _ = await self._make_servlet()
        await servlet._set_user_status(self.user_id, True)

        code, body = await servlet.on_GET(make_request(), self.user_id)

        self.assertEqual(code, 200)
        self.assertEqual(
            body,
            {"user_id": self.user_id, "hide_profile": True, "because_expired": False},
        )

    # ---------- POST ----------

    async def test_post_not_admin(self) -> None:
        servlet, _ = await self._make_servlet(is_admin=False)

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_POST(make_request({"hide_profile": True}), self.user_id)

        self.assertEqual(cm.exception.code, 403)
        # Rien ne doit avoir été écrit.
        in_list, _ = await servlet._get_user_status(self.user_id)
        self.assertFalse(in_list)

    async def test_post_unknown_user(self) -> None:
        servlet, _ = await self._make_servlet(user_exists=False)

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_POST(make_request({"hide_profile": True}), self.user_id)

        self.assertEqual(cm.exception.code, 404)

    async def test_post_empty_body(self) -> None:
        servlet, _ = await self._make_servlet()

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_POST(make_request(), self.user_id)

        self.assertEqual(cm.exception.code, 400)

    async def test_post_missing_property(self) -> None:
        servlet, _ = await self._make_servlet()

        with self.assertRaises(SynapseError) as cm:
            await servlet.on_POST(make_request({"foo": "bar"}), self.user_id)

        self.assertEqual(cm.exception.code, 400)

    async def test_post_non_boolean_value(self) -> None:
        servlet, _ = await self._make_servlet()

        for value in ("true", 1, None, [], {}):
            with self.subTest(value=value):
                with self.assertRaises(SynapseError) as cm:
                    await servlet.on_POST(
                        make_request({"hide_profile": value}), self.user_id
                    )
                self.assertEqual(cm.exception.code, 400)

    async def test_post_add_to_list(self) -> None:
        servlet, _ = await self._make_servlet()

        code, body = await servlet.on_POST(
            make_request({"hide_profile": True}), self.user_id
        )

        self.assertEqual(code, 200)
        self.assertEqual(body["user_id"], self.user_id)
        self.assertTrue(body["hide_profile"])
        self.assertFalse(body["because_expired"])

        in_list, because_expired = await servlet._get_user_status(self.user_id)
        self.assertTrue(in_list)
        self.assertFalse(because_expired)

    async def test_post_remove_from_list(self) -> None:
        servlet, _ = await self._make_servlet()
        await servlet._set_user_status(self.user_id, True)

        code, body = await servlet.on_POST(
            make_request({"hide_profile": False}), self.user_id
        )

        self.assertEqual(code, 200)
        self.assertFalse(body["hide_profile"])
        self.assertFalse(body["because_expired"])

        in_list, because_expired = await servlet._get_user_status(self.user_id)
        self.assertFalse(in_list)
        self.assertFalse(because_expired)

    async def test_post_is_idempotent(self) -> None:
        servlet, _ = await self._make_servlet()

        for _ in range(2):
            code, body = await servlet.on_POST(
                make_request({"hide_profile": True}), self.user_id
            )
            self.assertEqual(code, 200)
            self.assertTrue(body["hide_profile"])
            self.assertFalse(body["because_expired"])

        for _ in range(2):
            code, body = await servlet.on_POST(
                make_request({"hide_profile": False}), self.user_id
            )
            self.assertEqual(code, 200)
            self.assertFalse(body["hide_profile"])
            self.assertFalse(body["because_expired"])

    async def test_get_reflects_post_cache_invalidated(self) -> None:
        servlet, _ = await self._make_servlet()

        # Should put "False" in cache.
        _, body = await servlet.on_GET(make_request(), self.user_id)
        self.assertFalse(body["hide_profile"])
        self.assertFalse(body["because_expired"])

        await servlet.on_POST(make_request({"hide_profile": True}), self.user_id)

        _, body = await servlet.on_GET(make_request(), self.user_id)
        self.assertTrue(body["hide_profile"])
        self.assertFalse(body["because_expired"])

        await servlet.on_POST(make_request({"hide_profile": False}), self.user_id)

        _, body = await servlet.on_GET(make_request(), self.user_id)
        self.assertFalse(body["hide_profile"])
        self.assertFalse(body["because_expired"])