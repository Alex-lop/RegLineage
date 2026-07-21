"""Application-owned DataHub boundary."""

from reglineage.datahub.gateway import DataHubGateway, InMemoryDataHubGateway

__all__ = ["DataHubGateway", "InMemoryDataHubGateway"]
