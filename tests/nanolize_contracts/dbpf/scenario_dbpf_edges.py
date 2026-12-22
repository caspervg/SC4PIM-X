import datetime
import struct
import xml.dom.minidom

from sc4pimx.SC4Data import ConvertAPropToReadable, CreateAPropFromString
from sc4pimx.SC4DataFunctions import readCategoryDef, readPropertyDef
from sc4pimx.SC4DatTools import DatFile, SC4Entry, SC4Exemplar, WriteADat
from sc4pimx.SC4PropTiming import prop_temporal_state


def make_entry(body):
    entry = SC4Entry(struct.pack("<IIIII", 0x6534284A, 1, 2, 0, len(body)), 0, "x.dat")
    entry.content = entry.rawContent = body
    return entry


def text_exemplar(lines, signature="EQZT1###", parent="0x0,0x0,0x0"):
    head = [signature, "ParentCohort=Key:{%s}" % parent, "PropCount=0x%08X" % len(lines)]
    return SC4Exemplar(make_entry(("\r\n".join(head + lines) + "\r\n").encode("latin-1")), None)


def element(text):
    return xml.dom.minidom.parseString(text).documentElement


def definition(extra="", children="", kind="Uint32", prop_id="0x100"):
    return readPropertyDef(element('<PROPERTY Name="N" ID="%s" Type="%s" %s>%s</PROPERTY>'
                                   % (prop_id, kind, extra, children)))


class Log:
    def __init__(self):
        self.messages = []

    def LogError(self, message):
        self.messages.append(message.split(" : ")[0].split(": ")[0])

    def Increment(self):
        pass


def scenario_text_names_and_strings_with_colons_and_trailing_space():
    exemplar = text_exemplar([
        '0x00000300:{"SFX_Click"}=Uint32:0:{Sound: 0x10} ',
        '0x00000200:{"Name: with colon"}=String:1:{"a:b,c"}',
        '0x00000100:{"Lower"}=Uint32:2:{0X1f,31}',
    ])
    return exemplar.TextRep()


class Defs:
    """The property definitions an exemplar asks of the loaded plugins."""

    def __init__(self, counts):
        self.properties = {i: definition('Count="%d"' % n, prop_id="0x%x" % i) for i, n in counts.items()}


def scenario_text_string_with_non_ascii_and_control_characters():
    lines = ['0x00000200:{"S"}=String:1:{"caf\xe9\ttab"}']
    head = ["EQZT1###", "ParentCohort=Key:{0x0,0x0,0x0}", "PropCount=0x00000001"]
    entry = make_entry(("\r\n".join(head + lines) + "\r\n").encode("latin-1"))
    exemplar = SC4Exemplar(entry, Defs({0x200: 1}))
    return exemplar.GetProp(0x200), exemplar.BinaryRep(), exemplar.TextRep()


def scenario_binary_float_bool_and_signed_values():
    lines = ['0x00000001:{"F"}=Float32:3:{0.1,-2,100000000}', '0x00000002:{"B"}=Bool:0:{True}',
             '0x00000003:{"S"}=Sint32:2:{-1,0x7fffffff}', '0x00000004:{"L"}=Sint64:0:{-1}']
    head = ["EQZT1###", "ParentCohort=Key:{0x0,0x0,0x0}", "PropCount=0x00000004"]
    entry = make_entry(("\r\n".join(head + lines) + "\r\n").encode())

    defs = Defs({1: 3, 2: 1, 3: 2, 4: 1})
    binary = SC4Exemplar(entry, defs).BinaryRep()
    again = SC4Exemplar(make_entry(binary), defs)
    return binary, [again.GetProp(i) for i in (1, 2, 3, 4)], [again.GetPropObject(i).ToStr() for i in (1, 2, 3, 4)]


def scenario_empty_exemplar_and_cohort():
    return (text_exemplar([]).TextRep(), text_exemplar([], "CQZT1###").BinaryRep(),
            text_exemplar([]).GetPropRange(0, 0xFFFFFFFF))


def scenario_bool_words_from_a_string():
    prop = readPropertyDef(element('<PROPERTY Name="B" ID="0x1" Type="Bool" Count="3"/>'))
    return [CreateAPropFromString(prop, value) for value in (" TRUE , 0 ,abc", "0x10,-1,00", "", "True")]


def scenario_readable_text_with_escapes():
    exemplar = text_exemplar(['0x00000200:{"S"}=String:1:{"a\\nb"}', '0x00000201:{"U"}=Uint32:2:{2,3}'])
    options = '<OPTION Value="2" Name="Caf\u00e9"/><OPTION Value="COL:0" Name="x\u00df"/>'
    return (ConvertAPropToReadable(exemplar.GetPropObject(0x200), definition(kind="String")),
            ConvertAPropToReadable(exemplar.GetPropObject(0x201), definition(children=options)))


def scenario_lot_object_with_unknown_orientation_and_extra_values():
    values = "4,0x20,7,0,0,0,0,0,0,0,1,2,3,4,5,6,7"
    exemplar = text_exemplar(['0x88edc900:{"N"}=Uint32:17:{%s}' % values])
    return ConvertAPropToReadable(exemplar.GetPropObject(0x88EDC900), definition())


def scenario_property_definition_defaults_and_ranges():
    out = []
    for kind in ("Uint32", "Uint8", "Sint32", "Sint64", "Float32"):
        prop = definition('MinValue="0x2"', kind=kind)
        out.append((kind, prop.minVal, prop.maxVal, prop.Count, prop.ShowAsHex))
    ranged = definition('MinValue="1" MaxValue="0xff" Count="-1"')
    named = definition(prop_id="abc")
    return out, (ranged.minVal, ranged.maxVal, ranged.Count), named.ID, named.Options


def scenario_property_definition_option_groups():
    children = ('<OPTION Value="1" Name="a"/><HELP> SubMenuROOT one </HELP><OPTION Value="0x2" Name="b"/>'
                '<HELP>other help</HELP><OPTION Value="3" Name="c"/><FORMAT/>')
    prop = definition(children=children)
    return prop.Options, prop.OptionGroups, prop.ShowAsMap


def scenario_category_definition_with_filters_rules_and_presets():
    node = element(
        '<CATEGORY Name="C" ID="0x00000009" ParentID="0x00000008" img="i.png">'
        '<PROPERTIES><eval name="x" value="1+1"/>'
        '<PROPERTY ID="0x1" Value="v" Factor="1,2.5" PairedFactor="a,1,b,2,c" Set="s" Eval="e" Remove="yes"/>'
        '<PROPERTY ID="12" Value=""/></PROPERTIES>'
        '<PRESET Type=" T "><PROPERTIES><PROPERTY ID="0x2" Value="p"/></PROPERTIES></PRESET>'
        '<FILTERS><NEEDED ID="0x10" Value="0x2"/><NEEDED ID="17" Value=""/><NOT ID="0x12" Value="3"/></FILTERS>'
        '</CATEGORY>')
    cat = readCategoryDef(node)

    def rules(target):
        return {name: {key: getattr(target, name)[key] for key in getattr(target, name).keys()}
                for name in ("setProperties", "factorProperties", "pairedFactorProperties",
                             "programProperties", "evalProperties", "removeProperties")}

    return (cat.ID, cat.parentID, cat.Name, cat.imgName, cat.code, rules(cat), cat.filters.needed,
            cat.filters.notallowed, [(p.Name, p.Type, p.ID, rules(p)) for p in cat.presets])


def scenario_partial_and_impossible_date_rules():
    cases = [
        ['0xca7515cc:{"s"}=Uint8:2:{3,1}'],
        ['0x4a764564:{"d"}=Uint32:0:{5}'],
        ['0xca7515cc:{"s"}=Uint8:2:{13,1}', '0x4a764564:{"d"}=Uint32:0:{5}'],
        ['0xca7515cc:{"s"}=Uint8:2:{3,1}', '0x4a764564:{"d"}=Uint32:0:{0}'],
        ['0x0a751675:{"i"}=Uint32:0:{5}'],
        ['0x4a149631:{"t"}=Float32:2:{0,0}'],
        ['0x4a149631:{"t"}=Float32:0:{5}'],
    ]
    out = []
    for lines in cases:
        state = prop_temporal_state(text_exemplar(lines), datetime.date(2000, 6, 15), 720)
        out.append((state.active, state.has_time_rule, state.has_date_rule, state.time_active, state.date_active,
                    state.random_chance))
    return out


def scenario_entry_saved_with_text_content():
    entry = make_entry(b"")
    entry.content = "caf\xe9 \u0100"
    entry.Maj()
    return entry.rawContent, entry.filesize, entry.lenContent, entry.compressed, entry.dirty


def scenario_truncated_header(tmp_path):
    path = tmp_path / "short.dat"
    path.write_bytes(b"DBPF" + bytes(10))
    log = Log()
    package = DatFile(str(path), log, False)
    return list(package.entries), log.messages


def scenario_truncated_index_table(tmp_path):
    path = tmp_path / "cut.dat"
    WriteADat(str(path), [make_written(path)], None, False)
    path.write_bytes(path.read_bytes()[:-4])
    DatFile(str(path), None, False)


def scenario_truncated_index_table_is_logged(tmp_path):
    path = tmp_path / "cut.dat"
    WriteADat(str(path), [make_written(path)], None, False)
    path.write_bytes(path.read_bytes()[:-4])
    log = Log()
    try:
        DatFile(str(path), log, False)
    except struct.error as error:
        return log.messages, str(error)
    return log.messages


def make_written(path):
    entry = make_entry(b"body")
    entry.fileName = str(path)
    return entry


def scenario_cohort_file_loaded_with_its_body(tmp_path):
    path = tmp_path / "c.dat"
    entry = SC4Entry(struct.pack("<IIIII", 0x05342861, 1, 2, 0, 8), 0, str(path))
    entry.content = entry.rawContent = b"CQZB1###"
    WriteADat(str(path), [entry], None, False)
    return [(e.tgi, e.content, e.compressed, e.lenContent) for e in DatFile(str(path), None, False).entries]
