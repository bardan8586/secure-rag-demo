from .base import Authorizer, Decision
from .local import LocalAuthorizer

__all__ = ["Authorizer", "Decision", "LocalAuthorizer", "get_authorizer"]


def get_authorizer(settings) -> Authorizer:
    if settings.authz_backend == "spicedb":
        from .spicedb import SpiceDBAuthorizer

        return SpiceDBAuthorizer(settings.spicedb_endpoint, settings.spicedb_token,
                                 settings.schema_path, settings.relationships_path,
                                 insecure=settings.spicedb_insecure)
    return LocalAuthorizer(settings.schema_path, settings.relationships_path)
