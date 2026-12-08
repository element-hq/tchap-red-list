import logging
from typing import Tuple

from synapse.module_api import (
    DatabasePool,
    ModuleApi,
    cached,
)
from synapse.storage.database import LoggingTransaction

logger = logging.getLogger(__name__)

class RedListBase:
    def __init__(
        self, api: ModuleApi
    ):
        self._api = api
        # Required for @cached
        self.server_name = self._api.server_name

    @cached()
    async def _get_user_status(self, user_id: str) -> Tuple[bool, bool]:
        """Whether the given user is in the red list, and if so whether they have been
        added as a result of their account expiring.

        Args:
            user_id: the user to check.

        Returns:
            A tuple with the following values:
                * a boolean indicating whether the user is in the red list
                * a boolean indicating whether the user was added to the red list as a
                  result of their account expiring. Always False if the first value of
                  the tuple is False.
        """

        def _get_user_status_txn(txn: LoggingTransaction) -> Tuple[bool, bool]:
            row = DatabasePool.simple_select_one_txn(
                txn=txn,
                table="tchap_red_list",
                keyvalues={"user_id": user_id},
                retcols=["because_expired"],
                allow_none=True,
            )

            if row is None:
                return False, False

            return True, bool(row[0])

        return await self._api.run_db_interaction(
            "tchap_red_list_get_status",
            _get_user_status_txn,
        )

    async def _set_user_status(self, user_id: str, red_list: bool) -> None:
        """ Add or remove a user to the red list
        """

        def _set_user_status_txn(txn: LoggingTransaction) -> None:
            if red_list:
                txn.execute(
                    """
                    INSERT INTO tchap_red_list (user_id, because_expired)
                    VALUES (?, ?)
                    ON CONFLICT (user_id)
                    DO UPDATE SET because_expired = EXCLUDED.because_expired
                    """,
                    (user_id, False),
                )
            else:
                txn.execute(
                    "DELETE FROM tchap_red_list WHERE user_id = ?",
                    (user_id,),
                )

        await self._api.run_db_interaction(
            "tchap_red_list_set_status",
            _set_user_status_txn,
        )

        # Invalidate the cache
        self._get_user_status.invalidate((user_id,))