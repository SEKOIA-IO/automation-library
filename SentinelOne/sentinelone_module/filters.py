from management.common.query_filter import QueryFilter
from typing import ClassVar

from pydantic import BaseModel

from sentinelone_module.helpers import camelize


class BaseFilters(BaseModel):
    # SentinelOne query filter the fields are applied to: each subclass sets it
    query_filter_class: ClassVar[type[QueryFilter]]

    def to_query_filter(self) -> QueryFilter:
        assert getattr(
            self, "query_filter_class", None
        ), "Please define a SentinelOne `query_filter_class` class attribute on the model"
        query_filter = self.query_filter_class()

        for field_name in type(self).model_fields:
            if value := getattr(self, field_name):
                query_filter.apply(camelize(field_name), value)

        return query_filter
