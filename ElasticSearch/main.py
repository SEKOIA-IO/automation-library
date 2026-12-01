from elasticsearch_module import ElasticSearchModule
from elasticsearch_module.query_data_action import QueryDataAction


def main() -> None:
    module = ElasticSearchModule()

    module.register(QueryDataAction, "elasticsearch_query_data")

    module.run()


def fission_main() -> str:
    main()
    return "ok"


if __name__ == "__main__":
    main()
