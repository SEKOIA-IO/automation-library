"""GraphQL field selections given to pycti as `customAttributes`.

They are the results contract of the actions: changing them changes the results schema.
They only use fields that exist since OpenCTI 6.x, so one pycti pin works with every supported platform,
and they never embed `objects(all: true)` (report contents) or other unbounded connections.
"""

COMMON_META = """
createdBy { ... on Identity { id name entity_type } }
objectMarking { id definition_type definition }
objectLabel { id value }
"""

EXTERNAL_REFERENCES = """
externalReferences { edges { node { id source_name url external_id } } }
"""

INDICATOR_ATTRIBUTES = (
    """
id standard_id entity_type name description
pattern_type pattern indicator_types valid_from valid_until
x_opencti_score x_opencti_detection x_opencti_main_observable_type
confidence revoked created modified created_at updated_at
"""
    + COMMON_META
)

REPORT_ATTRIBUTES = (
    """
id standard_id entity_type name description published report_types
confidence revoked created modified created_at updated_at
"""
    + COMMON_META
    + EXTERNAL_REFERENCES
)

ATTACK_PATTERN_ATTRIBUTES = (
    """
id standard_id entity_type name description aliases
x_mitre_id x_mitre_platforms x_mitre_detection
confidence revoked created modified created_at updated_at
killChainPhases { id kill_chain_name phase_name x_opencti_order }
"""
    + COMMON_META
    + EXTERNAL_REFERENCES
)

# Every Stix-Domain-Object type (the lookup searches them all by default): one fragment per type or interface,
# with the identifying fields of pycti StixDomainObject.properties. Case covers Case-Incident / Rfi / Rft / Feedback.
SDO_ATTRIBUTES = (
    """
id standard_id entity_type parent_types representative { main secondary }
confidence revoked created modified created_at updated_at
"""
    + COMMON_META
    + EXTERNAL_REFERENCES
    + """
... on AttackPattern { name description aliases x_mitre_id }
... on Campaign { name description aliases }
... on Channel { name description aliases }
... on Event { name description aliases }
... on Incident { name description aliases }
... on Infrastructure { name description aliases }
... on IntrusionSet { name description aliases }
... on Malware { name description aliases }
... on Narrative { name description aliases }
... on ThreatActor { name description aliases }
... on Tool { name description aliases }
... on CourseOfAction { name description x_opencti_aliases x_mitre_id }
... on Vulnerability { name description x_opencti_aliases }
... on Identity { name description x_opencti_aliases identity_class }
... on Location { name description x_opencti_aliases }
... on Report { name description report_types published }
... on Grouping { name description context }
... on Note { attribute_abstract content note_types }
... on Opinion { opinion explanation }
... on ObservedData { first_observed last_observed number_observed }
... on Indicator { name description pattern_type pattern }
... on DataComponent { name description }
... on DataSource { name description }
... on MalwareAnalysis { result_name product }
... on Case { name description }
"""
)

SCO_ATTRIBUTES = (
    """
id standard_id entity_type observable_value x_opencti_description x_opencti_score created_at updated_at
"""
    + COMMON_META
    + EXTERNAL_REFERENCES
    + """
indicators(first: 10) { edges { node { id name pattern pattern_type x_opencti_score valid_until revoked } } }
... on StixFile { name hashes { algorithm hash } size mime_type }
... on Artifact { hashes { algorithm hash } mime_type }
"""
)

MARKING_ATTRIBUTES = """
id standard_id entity_type definition_type definition x_opencti_order x_opencti_color
created modified created_at updated_at
"""
