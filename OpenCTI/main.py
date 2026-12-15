from opencti_modules import OpenCTIModule
from opencti_modules.account_validator import OpenCTIAccountValidator
from opencti_modules.action_get_attack_pattern import GetAttackPatternByMitreId
from opencti_modules.action_get_entity import GetEntityByNameOrAlias
from opencti_modules.action_list_indicators import ListIndicators
from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions
from opencti_modules.action_list_reports import ListReports
from opencti_modules.action_observables import GetObservableExactMatch, SearchObservables

if __name__ == "__main__":
    module = OpenCTIModule()
    module.register_account_validator(OpenCTIAccountValidator)
    module.register(ListIndicators, "opencti_list_indicators")
    module.register(ListReports, "opencti_list_reports")
    module.register(GetAttackPatternByMitreId, "opencti_get_attack_pattern_by_mitre_id")
    module.register(GetEntityByNameOrAlias, "opencti_get_entity_by_name_or_alias")
    module.register(ListMarkingDefinitions, "opencti_list_marking_definitions")
    module.register(GetObservableExactMatch, "opencti_get_observable_exact_match")
    module.register(SearchObservables, "opencti_search_observables")
    module.run()
