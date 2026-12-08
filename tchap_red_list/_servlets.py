import re

from synapse.api.errors import Codes, SynapseError
from synapse.http.server import JsonResource
from synapse.http.servlet import RestServlet, parse_json_object_from_request
from synapse.http.site import SynapseRequest
from synapse.module_api import ModuleApi
from synapse.types import UserID

from tchap_red_list._base import RedListBase

PREFIX = "/_synapse/tchap/admin/tchap_red_list"


class TchapRedListAdminServlet(RedListBase, RestServlet):

    PATTERNS = [re.compile(rf"^{re.escape(PREFIX)}/(?P<user_id>[^/]*)$")]

    def __init__(self, api: ModuleApi):
        RestServlet.__init__(self)
        RedListBase.__init__(self, api)

    async def _check_admin_and_user(self, request: SynapseRequest, user_id: str) -> None:
        requester = await self._api.get_user_by_req(request)
        if not await self._api.is_user_admin(requester.user.to_string()):
            raise SynapseError(403, "You are not a server admin", Codes.FORBIDDEN)

        UserID.from_string(user_id)

        if await self._api.check_user_exists(user_id) is None:
            raise SynapseError(404, "Unknown user", Codes.NOT_FOUND)


    """Get the red list status

    GET  /_synapse/tchap/admin/tchap_red_list/<user_id>
    """
    async def on_GET(self, request: SynapseRequest, user_id: str):
        await self._check_admin_and_user(request, user_id)

        red_list, because_expired = await self._get_user_status(user_id)
        return 200, {"user_id": user_id, "hide_profile": red_list, "because_expired": because_expired}

    """Add or Remove an user on the red list
    
    POST /_synapse/tchap/admin/tchap_red_list/<user_id>  body: {"hide_profile": true|false}
    """
    async def on_POST(self, request: SynapseRequest, user_id: str):
        await self._check_admin_and_user(request, user_id)

        body = parse_json_object_from_request(request)
        desired_status = body.get("hide_profile")
        if not isinstance(desired_status, bool):
            raise SynapseError(
                400,
                "Property 'hide_profile' is required and must be a boolean",
                Codes.INVALID_PARAM,
            )

        await self._set_user_status(user_id, desired_status)
        return 200, {"user_id": user_id, "hide_profile": desired_status, "because_expired": False}


def register_red_list_admin_resource(api: ModuleApi) -> None:
    resource = JsonResource(api._hs)
    TchapRedListAdminServlet(api).register(resource)
    api.register_web_resource(PREFIX, resource)