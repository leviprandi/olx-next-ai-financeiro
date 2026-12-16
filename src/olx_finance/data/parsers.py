"""Adaptadores de comprovantes. Posições são relativas ao arquivo inventariado."""

import codecs
import csv
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from io import StringIO

from lxml import etree

from .normalize import CENTURY_2000, Unreadable, name

FIELDS = ("protocol", "date", "amount", "name", "tax_id", "center", "method", "destination", "copy")
PIPE = ("date", "name", "tax_id", "amount", "method", "center", "protocol", "copy", "destination")
FIXED = (
    ("date", 8),
    ("amount", 13),
    ("tax_id", 14),
    ("name", 40),
    ("center", 10),
    ("protocol", 14),
    ("method", 3),
    ("copy", 1),
)


@dataclass(frozen=True)
class Record:
    position: str
    layout: str
    fields: dict[str, str | None] = field(default_factory=dict)
    state: str = "intact"
    reason: str | None = None
    implicit_copy: bool = False
    fragment: str | None = None
    relevance: str | None = None
    century: int | None = None
    # True somente quando o parser demonstra uma fronteira física independente.
    bounded: bool = False


MAX_FRAGMENT = 8000


def gap(
    position: str,
    layout: str,
    reason: str,
    *,
    truncated: bool = False,
    fragment: str | None = None,
    relevance: str | None = None,
    bounded: bool = False,
    fields: dict[str, str | None] | None = None,
) -> Record:
    """Lacuna com o trecho original, quando delimitado, para classificar sua relevância."""
    if fragment is not None and len(fragment) > MAX_FRAGMENT:
        fragment, truncated = fragment[:MAX_FRAGMENT], True
    return Record(
        position,
        layout,
        state="truncated" if truncated else "gap",
        reason=reason,
        fragment=fragment,
        relevance=relevance,
        bounded=bounded and not truncated,
        fields=fields or {},
    )


def text_encoding(data: bytes) -> tuple[str, str]:
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if data.startswith(bom):
            return data.decode(encoding), encoding
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        # CP1252 é compatível com Latin-1 fora de C1. C1 é ambíguo e requer declaração.
        if any(0x80 <= byte <= 0x9F for byte in data):
            raise ValueError("codificacao_ambigua") from None
        return data.decode("latin-1"), "latin-1"


ALIASES = {
    "protocol": (
        "protocolo",
        "id protocolo",
        "nr protocolo",
        "numero protocolo",
        "numero do protocolo",
        "n protocolo",
        "no protocolo",
        "num protocolo",
        "cod protocolo",
        "codigo protocolo",
        "protocolo pagamento",
        "protocol",
        "id",
    ),
    "date": (
        "data",
        "data pagamento",
        "data do pagamento",
        "data de pagamento",
        "dt pagamento",
        "dt pgto",
        "data pgto",
        "dt pagto",
        "data pagto",
        "data do pgto",
        "date",
    ),
    "amount": (
        "valor",
        "valor pago",
        "valor pagamento",
        "valor do pagamento",
        "valor pgto",
        "vlr pago",
        "vlr",
        "valor r",
        "valor rs",
        "amount",
    ),
    "name": ("favorecido", "fornecedor", "nome", "beneficiario", "nome favorecido", "razao social"),
    "tax_id": (
        "cnpj",
        "cnpj fornecedor",
        "cnpj favorecido",
        "documento fornecedor",
        "cnpj cpf",
        "cpf cnpj",
    ),
    "center": ("centro custo", "centro de custo", "cc", "cod cc", "c custo"),
    "method": (
        "forma",
        "tipo",
        "forma pagamento",
        "meio pagamento",
        "meio de pagamento",
        "modalidade",
    ),
    "destination": (
        "conta",
        "conta destino",
        "conta de destino",
        "codigo barras",
        "destino",
        "dados bancarios",
    ),
    "copy": ("via", "n via", "no via", "num via", "numero via", "numero da via", "segunda via"),
    "issued_at": (
        "emitido",
        "emitido em",
        "data emissao",
        "data de emissao",
        "dt emissao",
        "emissao",
    ),
}
HEADINGS = {alias: key for key, aliases in ALIASES.items() for alias in aliases}
OTHER_LABELS = frozenset(
    {
        "vencimento",
        "data vencimento",
        "data de vencimento",
        "dt vencimento",
        "descricao",
        "obs",
        "observacao",
        "observacoes",
        "historico",
        "banco",
        "agencia",
        "status",
        "situacao",
        "autenticacao",
        "codigo autenticacao",
        "item",
        "seq",
        "sequencia",
    }
)


def headings(values) -> tuple[str | None, ...] | None:
    columns = tuple(HEADINGS.get(name(str(cell))) if cell is not None else None for cell in values)
    known = [column for column in columns if column]
    if len(known) >= 3 and {"protocol", "date", "amount"} & set(known):
        if len(set(known)) == len(known):
            return columns
    return None


def delimited_rows(source: str, delimiter: str):
    reader = csv.reader(StringIO(source, newline=""), delimiter=delimiter, strict=True)
    end = 0
    while True:
        start = end + 1
        try:
            cells = next(reader)
        except StopIteration:
            return
        except csv.Error:
            yield f"linhas:{start}-fim", None
            return
        end = reader.line_num
        position = f"linha:{start}" if end == start else f"linhas:{start}-{end}"
        yield position, cells


def _original_lines(lines: list[str], position: str, *, following=False) -> str:
    bounds = position.split(":")[1].split("-")
    start = int(bounds[0]) - 1
    end = None if following else int(bounds[-1])
    return "".join(lines[start:end])


def txt(data: bytes, *, encoding: str | None = None) -> Iterator[Record]:
    if encoding:
        text = data.decode(encoding)
    else:
        text, encoding = text_encoding(data)
    if any(ord(c) < 32 and c not in "\r\n\t" for c in text):
        yield gap("arquivo", "txt", "caractere_controle", fragment=text)
        return
    lines = text.splitlines()
    century = CENTURY_2000
    first = next((line for line in lines if line.strip()), "")
    if not first:
        yield gap("arquivo", "txt", "arquivo_vazio")
        return
    if ";" in first:
        original = StringIO(text, newline="").readlines()
        rows = delimited_rows(text, ";")
        columns = None
        unassigned = ()
        for position, cells in rows:
            layout = f"txt_semicolon:{encoding}"
            if cells is None:
                yield gap(
                    position,
                    layout,
                    "csv_malformado",
                    truncated=True,
                    fragment=_original_lines(original, position, following=True),
                )
            elif cells and any(cells):
                if columns is None:
                    columns = headings(cells)
                    if columns is None:
                        yield gap(
                            f"{position}-fim",
                            layout,
                            "cabecalho_desconhecido",
                            fragment=_original_lines(original, position, following=True),
                        )
                        return
                    metadata = {i for i, cell in enumerate(cells, 1) if name(cell) in OTHER_LABELS}
                    uncertain = any(
                        column is None and i not in metadata for i, column in enumerate(columns, 1)
                    )
                    unassigned = tuple(
                        key
                        for key in ("protocol", "tax_id", "date", "amount", "center", "copy")
                        if key not in columns and uncertain
                    )
                elif len(cells) == len(columns):
                    values = {k: v for k, v in zip(columns, cells) if k}
                    values.update(
                        {
                            (f"metadado:coluna:{i}" if i in metadata else f"coluna:{i}"): value
                            for i, (key, value) in enumerate(zip(columns, cells), 1)
                            if key is None
                        }
                    )
                    values.update({key: Unreadable("coluna sem alias") for key in unassigned})
                    yield Record(position, layout, values, century=century)
                else:
                    yield gap(
                        position,
                        layout,
                        "colunas_deslocadas",
                        fragment=_original_lines(original, position),
                    )
    elif "|" in first:
        original = StringIO(text, newline="").readlines()
        layout = f"txt_pipe:{encoding}"
        for position, cells in delimited_rows(text, "|"):
            if cells is None:
                yield gap(
                    position,
                    layout,
                    "csv_malformado",
                    truncated=True,
                    fragment=_original_lines(original, position, following=True),
                )
            elif cells and any(cells):
                if len(cells) == len(PIPE):
                    yield Record(position, layout, dict(zip(PIPE, cells)), century=century)
                else:
                    yield gap(
                        position,
                        layout,
                        "colunas_deslocadas",
                        fragment=_original_lines(original, position),
                    )
    else:
        layout = f"txt_fixed:{encoding}"
        for number, line in enumerate(re.split(r"\r\n|\n|\r", text), 1):
            if line.strip():
                position = f"linha:{number}"
                if len(line) != 103:
                    yield gap(
                        position,
                        layout,
                        "largura_invalida",
                        truncated=len(line) < 103,
                        fragment=line,
                    )
                else:
                    offset = 0
                    values = {}
                    for key, width in FIXED:
                        values[key] = line[offset : offset + width]
                        offset += width
                    yield Record(position, layout, values)


XML_RECORDS = {"pagamento", "Registro"}
# Lexer de fronteiras: comentários, CDATA, PI e aspas consomem tokens completos.
# Validação, entidades e leitura de cada campo ficam inteiramente com lxml.
TOKENS = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|"
    r"</?[A-Za-z_][\w.:-]*(?:[^<>\x22\x27]|\x22[^\x22]*\x22|\x27[^\x27]*\x27)*>|[^<]+",
    re.S,
)
TAG = re.compile(r"<(/?)([A-Za-z_][\w.:-]*)")
XML_DECL = re.compile(r"""^\ufeff?<\?xml\s+[^?]*?encoding\s*=\s*['"]([\w.-]+)['"]""", re.I)
XML_ENCODING = {
    "utf-8": "utf-8",
    "us-ascii": "ascii",
    "ascii": "ascii",
    "iso-8859-1": "latin-1",
    "latin-1": "latin-1",
    "windows-1252": "cp1252",
    "utf-16": "utf-16",
}


def strict_xml(data: bytes):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("dtd")
    return root


def leaf(element):
    if element is None:
        return None
    if len(element):
        return Unreadable(etree.tostring(element, encoding="unicode", with_tail=False))
    return element.text or ""


def direct(element, key):
    if element is None:
        return None
    children = element.findall(key)
    if len(children) > 1:
        return Unreadable(
            "".join(etree.tostring(c, encoding="unicode", with_tail=False) for c in children)
        )
    return children[0] if children else None


V1_FIELDS = {
    "protocol": "protocolo",
    "date": "dataPagamento",
    "amount": "valor",
    "center": "centroCusto",
    "method": "tipo",
    "description": "descricao",
    "authentication": "autenticacao",
}
V2_ATTRIBUTES = {
    "protocol": "protocolo",
    "date": "data",
    "amount": "vlr",
    "method": "forma",
    "copy": "via",
    "issued_at": "emitido",
}


def preserve_xml_extensions(node, result, known_children, known_attributes):
    extensions = {
        f"xml_atributo:{key}": value
        for key, value in node.attrib.items()
        if key not in known_attributes
    }
    extensions.update(
        {
            f"xml_filho:{position}": etree.tostring(child, encoding="unicode", with_tail=False)
            for position, child in enumerate(node, 1)
            if isinstance(child.tag, str) and child.tag not in known_children
        }
    )
    for number, text in _text_runs(node):
        if text.strip():
            extensions[f"xml_texto:{number}"] = text
    if extensions:
        result.update(extensions)
        for key in ("protocol", "date", "amount", "tax_id", "center", "copy"):
            if result.get(key) is None:
                result[key] = Unreadable("estrutura XML não mapeada")
    return bool(extensions)


def xml_record(node, position: str, state: str) -> Record:
    if node.tag == "pagamento":
        result = {key: xml_value(node, tag) for key, tag in V1_FIELDS.items()}
        result |= nested_values(node, "favorecido", {"name": "nome", "tax_id": "cnpj"})
        result.update(
            {
                "destination": xml_original(node, "contaDestino"),
                "barcode": xml_original(node, "codigoBarras"),
            }
        )
        copy = direct(node, "segundaVia")
        if isinstance(copy, Unreadable):
            result["copy"] = copy
        elif copy is not None:
            raw = leaf(copy) if not len(copy) else None
            indicator = raw.strip().casefold() if raw else ""
            if len(copy) or indicator in ("", "2", "true", "sim", "yes"):
                result["copy"] = "2"
                result["copy_original"] = xml_original(node, "segundaVia")
                result["issued_at"] = xml_value(copy, "emitido") or copy.get("emitido")
            elif indicator in ("1", "false", "nao", "não", "no"):
                result["copy"] = "1"
                result["copy_original"] = xml_original(node, "segundaVia")
            else:
                result["copy"] = Unreadable(raw)
        extended = preserve_xml_extensions(
            node,
            result,
            {*V1_FIELDS.values(), "favorecido", "contaDestino", "codigoBarras", "segundaVia"},
            (),
        )
        result["xml_origem"] = etree.tostring(node, encoding="unicode", with_tail=False)
        return Record(
            position,
            "xml_v1",
            result,
            state,
            implicit_copy=copy is None and not extended,
            century=CENTURY_2000,
        )

    result = {key: node.get(attr) for key, attr in V2_ATTRIBUTES.items()}
    fav = direct(node, "Fav")
    result.update(
        {
            "center": xml_value(node, "CC"),
            "description": xml_value(node, "Obs"),
            "destination": xml_original(node, "Conta"),
            "barcode": xml_original(node, "CodBarras"),
        }
    )
    if isinstance(fav, Unreadable):
        result.update(name=fav, tax_id=fav)
    elif fav is not None:
        for key, attr in (("name", "nome"), ("tax_id", "cnpj")):
            attribute, child = fav.get(attr), xml_value(fav, attr)
            if attribute is not None and child is not None and attribute != child:
                result[key] = Unreadable(f"{attribute}\n{child}")
            else:
                result[key] = attribute if attribute is not None else child
        if result["name"] is None and not len(fav):
            result["name"] = fav.text
    extended = preserve_xml_extensions(
        node, result, {"Fav", "CC", "Obs", "Conta", "CodBarras"}, V2_ATTRIBUTES.values()
    )
    return Record(
        position,
        "xml_v2",
        result,
        state,
        implicit_copy="via" not in node.attrib and not extended,
        century=CENTURY_2000,
    )


def xml_value(parent, key):
    node = direct(parent, key)
    return node if isinstance(node, Unreadable) else leaf(node)


def nested_values(node, key, mapping):
    parent = direct(node, key)
    return {
        field: parent if isinstance(parent, Unreadable) else xml_value(parent, tag)
        for field, tag in mapping.items()
    }


def xml_original(parent, key):
    node = direct(parent, key)
    if node is None or isinstance(node, Unreadable):
        return node
    return etree.tostring(node, encoding="unicode", with_tail=False)


def xml(data: bytes) -> Iterator[Record]:
    try:
        root = strict_xml(data)
    except etree.XMLSyntaxError:
        yield from recover_xml(data)
        return

    yield from segments(root, "elemento:1")


def _record_like(node) -> bool:
    return isinstance(node.tag, str) and etree.QName(node).localname in XML_RECORDS


def _atom(position: str, reason: str, value: str) -> Record:
    """Conteúdo XML fora dos caminhos contratados, conservado para revisão."""
    return gap(position, "xml", reason, fragment=value)


def _attribute_atoms(attributes, position: str):
    for key, value in attributes.items():
        if value.strip():
            yield _atom(f"{position}@{key}", "elemento_desconhecido", value)


def _relative(ancestor, node) -> str:
    """Caminho posicional de ``node`` a partir de ``ancestor``, como na visita principal."""
    steps = []
    while node is not ancestor:
        parent = node.getparent()
        steps.append(str(parent.index(node) + 1))
        node = parent
    return "/" + "/".join(reversed(steps)) if steps else ""


def _top_records(node):
    """Elementos com forma de registro sob ``node`` que não estão dentro de outro deles."""
    found = []
    for item in node.iterdescendants():
        if _record_like(item) and not any(
            _record_like(parent)
            for parent in item.iterancestors()
            if parent is not node and node in parent.iterancestors()
        ):
            found.append(item)
    return found


def _without(node, removed) -> str:
    """Serialização de ``node`` sem as subárvores removidas; os ``tail`` ficam no lugar."""
    clone = etree.fromstring(etree.tostring(node, with_tail=False))
    paths = [_relative(node, item) for item in removed]
    targets = []
    for path in paths:
        target = clone
        for step in path.strip("/").split("/"):
            target = target[int(step) - 1]
        targets.append(target)
    for target in targets:
        parent, tail = target.getparent(), target.tail
        previous = target.getprevious()
        if tail:
            if previous is not None:
                previous.tail = (previous.tail or "") + tail
            else:
                parent.text = (parent.text or "") + tail
        parent.remove(target)
    return etree.tostring(clone, encoding="unicode", with_tail=False)


def _text_runs(node):
    """Texto contínuo entre marcas de elemento. Comentários e PI não o dividem (CDATA já é
    texto no lxml), pois não alteram o conteúdo. Cada sequência leva o número de elementos
    que a precedem no pai."""
    run, number = [node.text or ""], 0
    for child in node:
        if isinstance(child.tag, str):
            yield number, "".join(run)
            run, number = [], number + 1
        run.append(child.tail or "")
    yield number, "".join(run)


def _record_segments(node, path, *, nested: bool):
    """Elemento com forma de registro. Registros internos são segmentos separados.

    Sem registros internos, um ``pagamento``/``Registro`` íntegro vira registro. Aninhado
    ou com namespace, é lacuna própria. Com registros internos, a evidência do externo
    (sem as subárvores internas) e a de cada interno ficam em ocorrências distintas.
    """
    inner = _top_records(node)
    if not inner:
        if not nested and node.tag in XML_RECORDS:
            yield xml_record(node, path, "intact")
        else:
            reason = "registro_aninhado" if nested else "namespace_desconhecido"
            fragment = etree.tostring(node, encoding="unicode", with_tail=False)
            yield gap(path, "xml", reason, fragment=fragment)
        return
    yield gap(path, "xml", "registros_aninhados", fragment=_without(node, inner))
    for item in inner:
        yield from _record_segments(item, path + _relative(node, item), nested=True)


def segments(node, path):
    """Segmentação do XML estrito em evidências independentes e com proveniência.

    Registros (``pagamento``/``Registro``) seguem o layout documentado. Fora deles, cada
    valor de atributo e cada texto contínuo é uma evidência atômica (``_atom``), nunca
    combinada com outra nem excluída pelos sinais de outra.
    """
    if not isinstance(node.tag, str):
        return
    if _record_like(node):
        yield from _record_segments(node, path, nested=False)
        return
    yield from _attribute_atoms(node.attrib, path)
    for number, text in _text_runs(node):
        if text.strip():
            yield _atom(f"{path}:texto:{number}", "texto_nao_segmentado", text)
    for number, child in enumerate(node, 1):
        yield from segments(child, f"{path}/{number}")


def _xml_text(literal: str) -> str:
    """Texto de um token fora de registro, com entidades resolvidas como no modo estrito."""
    try:
        return strict_xml(f"<x>{literal}</x>".encode()).text or ""
    except etree.XMLSyntaxError:
        return literal


def _tag_attributes(literal: str, key: str):
    """Atributos de uma marca de abertura lidos pelo lxml; ``None`` se a marca não é válida."""
    source = literal if literal.endswith("/>") else f"{literal}</{key}>"
    try:
        return strict_xml(source.encode()).attrib
    except etree.XMLSyntaxError:
        return None


def _bounded_v2_fields(text: str, closing: list[str]) -> dict | None:
    """Confere o contexto antes de limitar o alcance de um Registro malformado."""
    if not closing:
        return None
    try:
        node = strict_xml((text + "".join(f"</{tag}>" for tag in closing)).encode())
    except etree.XMLSyntaxError:
        return None
    if node.tag != "Registro":
        return None
    record = xml_record(node, "segmento", "recovered")
    if any(key.startswith("xml_") for key in record.fields):
        return None
    if any(isinstance(value, Unreadable) for value in record.fields.values()):
        return None
    for child in node:
        if not isinstance(child.tag, str):
            continue
        if child.tag == "Fav":
            if set(child.attrib) - {"nome", "cnpj"} or any(
                leaf.tag not in ("nome", "cnpj") or len(leaf) or leaf.attrib
                for leaf in child
                if isinstance(leaf.tag, str)
            ):
                return None
        elif child.attrib or len(child):
            return None
    return record.fields


def recover_xml(data: bytes) -> Iterator[Record]:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16")
    else:
        declaration = XML_DECL.match(data[:512].decode("latin-1"))
        encoding = XML_ENCODING.get(declaration[1].lower()) if declaration else "utf-8-sig"
        if not encoding:
            yield gap("arquivo", "xml", "codificacao_desconhecida")
            return
        text = data.decode(encoding)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)|\bxmlns(?:[:\w.-]+)?\s*=", text, re.I):
        yield gap("arquivo", "xml", "contexto_xml_nao_recuperavel")
        return

    pos = 0
    start = None
    stack = []
    poisoned = False
    seen = False
    run, run_start = [], None  # texto contínuo fora de registro, como em ``_text_runs``
    while pos < len(text):
        token = TOKENS.match(text, pos)
        if token is None:
            # Um comentário, CDATA, PI ou atributo aberto pode conter marcas aparentes.
            yield gap(
                f"caracteres:{start if start is not None else pos}-fim",
                "xml",
                "limite_lexico_desconhecido",
                truncated=True,
                fragment=text[start if start is not None else pos :],
            )
            return
        offset, pos = pos, token.end()
        literal = token[0]
        tag = TAG.match(literal)
        if tag is None:
            if start is None:
                run_start = offset if run_start is None else run_start
                if literal.startswith("<![CDATA["):
                    run.append(literal[9:-3])
                elif not literal.startswith(("<!--", "<?")):
                    run.append(_xml_text(literal))
            continue

        closing, key = tag.groups()
        empty = literal.endswith("/>")
        if start is None:
            if "".join(run).strip():
                yield _atom(
                    f"caracteres:{run_start}-{offset}",
                    "texto_nao_segmentado",
                    "".join(run),
                )
            run, run_start = [], None
            attributes = None if closing else _tag_attributes(literal, key)
            if key in XML_RECORDS and not closing:
                start = offset
                poisoned = nested = False
                stack = [] if empty else [key]
                outer = key
                recovered_fields = (
                    {name: attributes.get(attr) for name, attr in V2_ATTRIBUTES.items()}
                    if key == "Registro" and attributes is not None
                    else {}
                )
                protocol_count = 0
                protocol_start = None
                canonical_v2 = None
            elif key in XML_RECORDS or ":" in key or (not closing and attributes is None):
                yield gap(
                    f"caracteres:{offset}-{pos}", "xml", "elemento_nao_segmentado", fragment=literal
                )
            elif attributes:
                yield from _attribute_atoms(attributes, f"caracteres:{offset}-{pos}")
        elif not closing:
            local = key.rsplit(":", 1)[-1]
            if local == "protocolo" and outer == "pagamento":
                protocol_count += 1
                if key == local and len(stack) == 1 and not empty and not poisoned:
                    protocol_start = offset
            nested |= local in XML_RECORDS
            poisoned |= local in XML_RECORDS
            if not empty:
                stack.append(key)
        elif stack[-1] == key:
            if key == "protocolo" and len(stack) == 2 and protocol_start is not None:
                try:
                    recovered_fields["protocol"] = leaf(
                        strict_xml(text[protocol_start:pos].encode("utf-8"))
                    )
                except etree.XMLSyntaxError:
                    pass
                protocol_start = None
            stack.pop()
        elif key == stack[0]:
            # Fechamento original do registro existe, mas o conteúdo não é bem formado.
            if outer == "Registro" and not nested and not poisoned:
                canonical_v2 = _bounded_v2_fields(text[start:offset], list(reversed(stack)))
            stack.clear()
            poisoned = True
        else:
            poisoned = True

        if start is not None and not stack:
            position = f"caracteres:{start}-{pos}"
            try:
                node = strict_xml(text[start:pos].encode("utf-8"))
            except etree.XMLSyntaxError:
                poisoned = True
            if poisoned:
                # Com outro registro iniciado dentro, os limites entre eles não são demonstrados.
                yield gap(
                    position,
                    "xml_v2" if canonical_v2 is not None else "xml",
                    "registro_malformado",
                    fragment=text[start:pos],
                    bounded=not nested,
                    fields=(
                        canonical_v2 or recovered_fields
                        if not nested and protocol_count <= 1
                        else None
                    ),
                )
                seen = True
            else:
                yield xml_record(node, position, "recovered")
                seen = True
            start = None
    if "".join(run).strip():
        yield _atom(
            f"caracteres:{run_start}-fim",
            "texto_nao_segmentado",
            "".join(run),
        )
    if start is not None:
        yield gap(
            f"caracteres:{start}-fim",
            "xml",
            "registro_truncado",
            truncated=True,
            fragment=text[start:],
        )
    elif not seen:
        yield gap("arquivo", "xml", "sem_registro_recuperado")
