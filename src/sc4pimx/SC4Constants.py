# DBPF entry types
EXEMPLAR_TYPE = 0x6534284A
S3D_TYPE = 0x5AD0E817
FSH_TYPE = 0x7AB50E44
LTEXT_TYPE = 0x2026960B

# DBPF groups; the network ones also hold the textures and models that Maxis shares.
NETWORK_FSH_GROUP = 0x1ABE787D
NETWORK_S3D_GROUP = 0xBADB57F1
T21_GROUP_ID = 0x89AC5643

# Exemplar properties
PROP_EXEMPLAR_TYPE = 0x00000010
PROP_EXEMPLAR_NAME = 0x00000020
PROP_EXEMPLAR_ID = 0x00000021
RKT0, RKT1, RKT2, RKT3, RKT4, RKT5 = range(0x27812820, 0x27812826)  # model resource keys
RKT4XM = 0x27812924  # RKT4 for a model mirrored on a flipped tile

T21_EXEMPLAR_KIND = 0x21  # value of PROP_EXEMPLAR_TYPE
T21_CATEGORY_ID = 0x7A21C001  # new_properties.xml category
