"""Verificador determinístico IDP-06, centro efetivo R1 e seleção de via QDD-05.

Consome apenas ``Request``, ``InterpretedRequest`` e ``RetrievalResult``. Não consulta
dados nem usa confiança do modelo. Lacunas que não podem ser expressas no contrato (defeito
ou conflito sem registro de ``DataIssue``) interrompem com ``VerificationError``: o fluxo
trata como escalonamento com o motivo indicado, nunca como envio.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from olx_finance.agent.temporal import resolve_date
from olx_finance.contracts.interpretation import (
    Clue,
    Intent,
    InterpretedRequest,
    MentionStatus,
    Precision,
)
from olx_finance.contracts.policy import DecisionReason
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import (
    CoverageStatus,
    DataIssue,
    IssueKind,
    PaymentCandidate,
    PaymentOccurrence,
    Quality,
    RetrievalResult,
    SourceRef,
    SourceState,
)
from olx_finance.contracts.verification import (
    CenterOrigin,
    EffectiveCenter,
    IdentificationResult,
    IdentificationStatus,
    InvestigationLead,
    InvestigationReason,
)
from olx_finance.data import normalize as norm

from .clues import Clues, Compat, amount_window, extract_clues, protocol_key
from .directory import OrgDirectory, normalize_center

CRITICAL_FIELDS = ("protocol", "supplier_id", "payment_date", "amount_cents")
_VIA_FIELDS = (*CRITICAL_FIELDS, "copy_number")
_CLUE_FACTS = {
    Clue.SUPPLIER: "supplier_id",
    Clue.TAX_ID: "supplier_id",
    Clue.DATE: "payment_date",
    Clue.AMOUNT: "amount_cents",
}
_STATE_RANK = {
    SourceState.INTACT: 0,
    SourceState.RECOVERED_VALIDATED: 1,
    SourceState.QUARANTINED: 2,
}


class VerificationError(RuntimeError):
    """Impedimento que o contrato não representa; sempre resulta em escalonamento seguro."""

    def __init__(self, reason: DecisionReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class SelectedVia:
    occurrence: PaymentOccurrence
    disagreement: bool


def _present(fact) -> bool:
    return fact.quality == Quality.PRESENT


def _valid_via(occurrence: PaymentOccurrence) -> bool:
    return occurrence.source.state != SourceState.QUARANTINED and all(
        _present(getattr(occurrence, name)) for name in _VIA_FIELDS
    )


def _completeness(occurrence: PaymentOccurrence) -> int:
    names = (*CRITICAL_FIELDS, "cost_center", "copy_number")
    return sum(_present(getattr(occurrence, name)) for name in names)


def _coverage_state(retrieval: RetrievalResult) -> tuple[bool, list[str]]:
    required = [r for r in retrieval.coverage if r.required]
    if not required:
        raise VerificationError(DecisionReason.TECHNICAL_FAILURE, "cobertura obrigatória ausente")
    incomplete = [
        r for r in required if r.status in (CoverageStatus.FAILED, CoverageStatus.PENDING)
    ]
    issue_ids = [i for r in incomplete for i in r.issue_ids]
    if any(not item.issue_ids for item in incomplete):
        raise VerificationError(
            DecisionReason.TECHNICAL_FAILURE,
            "consulta obrigatória incompleta sem defeito registrado",
        )
    if not incomplete and not any(item.status == CoverageStatus.EXECUTED for item in required):
        raise VerificationError(
            DecisionReason.TECHNICAL_FAILURE, "sem consulta obrigatória executada"
        )
    return not incomplete, issue_ids


def verified_duplicate_sources(
    retrieval: RetrievalResult, protocol: str | None
) -> frozenset[SourceRef]:
    if protocol is None:
        return frozenset()
    verified_ids = {
        ident
        for query in retrieval.coverage
        if (
            (query.query == "investigacao_lacunas" and not query.required)
            or (query.query == "equivalencia_xml" and query.required)
        )
        and query.status == CoverageStatus.EXECUTED
        for ident in query.issue_ids
    }
    return frozenset(
        issue.source
        for issue in retrieval.issues
        if issue.issue_id in verified_ids
        and issue.kind == IssueKind.VERIFIED_DUPLICATE
        and issue.scope == f"protocolo:{protocol}"
        and issue.source is not None
    )


def select_via(candidate: PaymentCandidate, retrieval: RetrievalResult) -> SelectedVia:
    """QDD-05: segunda via válida; desempate estável; nunca recorre à primeira via."""
    ordered = sorted(candidate.occurrences, key=lambda o: -(o.copy_number.value or 0))
    top_number = ordered[0].copy_number.value or 0
    group = [o for o in ordered if (o.copy_number.value or 0) == top_number]
    valid = [o for o in group if _valid_via(o)]
    # Uma via de número desconhecido só pode superar a selecionada se esta não for a segunda.
    unknown_via = any(not _present(o.copy_number) for o in ordered) and top_number < 2
    if not valid or unknown_via:
        issues = {i.issue_id: i for i in retrieval.issues}
        registered = [issues[i] for i in candidate.issue_ids if i in issues]
        if not any(i.kind in _DEFECTS for i in registered):
            raise VerificationError(
                DecisionReason.QUALITY, "via mais recente inválida sem defeito registrado"
            )
        raise _Defect(tuple(i.issue_id for i in registered if i.kind in _DEFECTS))
    valid.sort(
        key=lambda o: (
            _STATE_RANK[o.source.state],
            -_completeness(o),
            o.source.file_id,
            o.source.position,
            o.occurrence_id,
        )
    )
    signatures = {(o.supplier_id.value, o.payment_date.value, o.amount_cents.value) for o in valid}
    others = {
        (o.supplier_id.value, o.payment_date.value, o.amount_cents.value)
        for o in candidate.occurrences
        if _valid_via(o) and o not in group
    }
    return SelectedVia(valid[0], disagreement=len(signatures) > 1 or bool(others - signatures))


def _dismissible(issue: DataIssue, candidate: PaymentCandidate, via: PaymentOccurrence) -> bool:
    """Defeito comprovadamente irrelevante de uma via alternativa (A8).

    Somente campo ausente ou vazio de uma via anterior, sem valor presente que contradiga a
    via selecionada. Campos inválidos ou ilegíveis podem esconder divergência e permanecem.
    """
    if issue.kind != IssueKind.INVALID_FIELD or issue.source is None:
        return False
    alternate = next(
        (
            o
            for o in candidate.occurrences
            if (o.source.file_id, o.source.position)
            == (issue.source.file_id, issue.source.position)
        ),
        None,
    )
    if alternate is None or alternate.occurrence_id == via.occurrence_id:
        return False
    selected = via.copy_number.value or 0
    earlier = (
        alternate.copy_number.value < selected
        if _present(alternate.copy_number)
        else selected == 2 and alternate.copy_number.quality != Quality.INVALID
    )
    comparable = {"protocol", "supplier_id", "payment_date", "amount_cents", "cost_center"}
    absent = (Quality.ORIGINAL_ABSENT, Quality.ORIGINAL_EMPTY)
    if not earlier or any(
        name in comparable and getattr(alternate, name).quality not in absent
        for name in issue.affected_fields
        if name != "copy_number" or _present(alternate.copy_number)
    ):
        return False
    for name in ("supplier_id", "payment_date", "amount_cents", "cost_center"):
        mine, other = getattr(via, name), getattr(alternate, name)
        if _present(mine) and _present(other):
            if mine.value != other.value:
                return False
    return True


_RELATED_FIELDS = {"fornecedor", "cnpj", "valor", "data"}


def _alien_fragment(issue: DataIssue, excluded: list[PaymentCandidate]) -> bool:
    """Fragmento documental comprovadamente não material (E07).

    A origem é o registro de outro pagamento identificado, já recuperado e incompatível com
    o pedido. O fragmento coincide apenas em fornecedor, CNPJ, valor ou data: sem protocolo
    pedido, centro ou conflito. Fragmento sem origem identificada permanece impedimento.
    """
    if (
        issue.kind != IssueKind.UNPARSED_FRAGMENT
        or issue.scope != "documental"
        or issue.source is None
        or not issue.affected_fields
        or not set(issue.affected_fields) <= _RELATED_FIELDS
    ):
        return False
    key = (issue.source.file_id, issue.source.position)
    return any(
        (o.source.file_id, o.source.position) == key
        # A incompatibilidade só é prova se a extração do candidato é íntegra: sem defeito
        # registrado, sem fonte em quarentena e com os campos críticos presentes.
        and not candidate.issue_ids
        and all(
            x.source.state != SourceState.QUARANTINED
            and all(_present(getattr(x, name)) for name in CRITICAL_FIELDS)
            for x in candidate.occurrences
        )
        for candidate in excluded
        for o in candidate.occurrences
    )


_DEFECTS = {
    IssueKind.SOURCE_UNAVAILABLE,
    IssueKind.INVALID_FIELD,
    IssueKind.UNPARSED_FRAGMENT,
    IssueKind.LOOKUP_FAILURE,
}


_FACT_LABELS = {
    "supplier_id": {"supplier_id", "supplier_name", "fornecedor", "cnpj"},
    "payment_date": {"payment_date", "data"},
    "amount_cents": {"amount_cents", "valor"},
}
_LOCAL_FACT_LABELS = frozenset().union(*_FACT_LABELS.values())


def _shared_facts(one: PaymentOccurrence, other: PaymentOccurrence) -> int:
    return sum(
        _present(getattr(one, name))
        and _present(getattr(other, name))
        and getattr(one, name).value == getattr(other, name).value
        for name in ("supplier_id", "payment_date", "amount_cents")
    )


def _refuted_issue(issue: DataIssue, refuted) -> bool:
    """Contraprova local vale apenas para lacunas delimitadas de atributos financeiros."""
    affected = set(issue.affected_fields)
    if (
        issue.source is None
        or not affected
        or not affected <= _LOCAL_FACT_LABELS
        or not (
            (issue.kind == IssueKind.UNPARSED_FRAGMENT and issue.scope == "documental")
            or (issue.kind == IssueKind.INVALID_FIELD and issue.scope is None)
        )
    ):
        return False
    fields = refuted.get((issue.source.file_id, issue.source.position), ())
    return any(not (_FACT_LABELS[name] & affected) for name in fields)


class _Defect(Exception):
    def __init__(self, issue_ids: tuple[str, ...]) -> None:
        self.issue_ids = issue_ids


class DeterministicVerifier:
    def __init__(self, directory: OrgDirectory) -> None:
        self.directory = directory

    # --- R1 / AUT-02 ------------------------------------------------------------------
    def effective_center(
        self, candidate: PaymentCandidate, via: PaymentOccurrence, retrieval: RetrievalResult
    ) -> EffectiveCenter:
        issues = {i.issue_id: i for i in retrieval.issues}
        for issue_id in candidate.issue_ids:
            if issues[issue_id].kind == IssueKind.MATERIAL_CONFLICT and (
                "cost_center" in issues[issue_id].affected_fields
            ):
                raise VerificationError(DecisionReason.CONFLICT, "conflito material de centro")
        if via.cost_center.quality == Quality.PRESENT:
            center = normalize_center(via.cost_center.value)
            if center is None:
                return EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED)
            return EffectiveCenter(
                center_id=center, origin=CenterOrigin.EXPLICIT, evidence_refs=(via.occurrence_id,)
            )
        explicit = self._explicit_from_peers(candidate, via)
        if explicit is not None:
            return explicit
        absent = via.cost_center.quality in (Quality.ORIGINAL_ABSENT, Quality.ORIGINAL_EMPTY)
        reliable = via.source.state in (SourceState.INTACT, SourceState.RECOVERED_VALIDATED)
        supplier = via.supplier_id.value
        if absent and reliable and supplier is not None:
            default = self.directory.default_cost_center(supplier)
            if default is not None:
                return EffectiveCenter(
                    center_id=default,
                    origin=CenterOrigin.DEFAULT,
                    evidence_refs=(via.occurrence_id, f"fornecedor:{supplier}"),
                )
        return EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED)

    def _explicit_from_peers(
        self, candidate: PaymentCandidate, via: PaymentOccurrence
    ) -> EffectiveCenter | None:
        """Centro explícito e confiável de outra ocorrência do mesmo protocolo (R1 entre ocorrências)."""
        found: dict[str, list[str]] = {}
        for other in candidate.occurrences:
            if other.occurrence_id == via.occurrence_id or not _valid_via(other):
                continue
            if other.source.state == SourceState.QUARANTINED:
                continue
            if (other.supplier_id.value, other.amount_cents.value, other.payment_date.value) != (
                via.supplier_id.value,
                via.amount_cents.value,
                via.payment_date.value,
            ):
                continue
            center = (
                normalize_center(other.cost_center.value) if _present(other.cost_center) else None
            )
            if center is not None:
                found.setdefault(center, []).append(other.occurrence_id)
        if len(found) > 1:
            raise VerificationError(DecisionReason.CONFLICT, "centros explícitos divergentes")
        if found:
            center, refs = next(iter(found.items()))
            return EffectiveCenter(
                center_id=center, origin=CenterOrigin.EXPLICIT, evidence_refs=tuple(sorted(refs))
            )
        return None

    def _matches(self, request, mention, candidate, via, retrieval):
        literal = mention.literal
        match mention.field:
            case Clue.PROTOCOL:
                return (
                    None
                    if candidate.protocol is None
                    else protocol_key(literal) == protocol_key(candidate.protocol)
                )
            case Clue.SUPPLIER:
                supplier = via.supplier_id.value
                if supplier is None:
                    return None
                return self.directory.supplier_matches(
                    literal,
                    supplier,
                    approximate=mention.precision in (Precision.APPROXIMATE, Precision.PARTIAL),
                )
            case Clue.TAX_ID:
                if via.supplier_id.value is None:
                    return None
                try:
                    return norm.tax_id(literal) == norm.tax_id(via.supplier_id.value)
                except ValueError:
                    return None
            case Clue.COST_CENTER:
                try:
                    center = self.effective_center(candidate, via, retrieval).center_id
                except VerificationError:
                    return None
                try:
                    stated = norm.center(literal)
                except ValueError:
                    stated = normalize_center(literal)
                return None if center is None or stated is None else center == stated
            case Clue.DATE:
                window = resolve_date(literal, request.requester.reference_at)
                day = via.payment_date.value
                if (
                    window is not None
                    and via.source.state != SourceState.QUARANTINED
                    and via.payment_date.quality == Quality.INVALID
                    and via.payment_date.original
                ):
                    # Data ambígua dia/mês: refuta só se nenhuma leitura cabe na janela;
                    # caber numa leitura nunca confirma (continua desconhecido).
                    readings = norm.ambiguous_readings(via.payment_date.original)
                    if len(readings) == 2 and not any(window.contains(d) for d in readings):
                        return False
                return None if window is None or day is None else window.contains(day)
            case Clue.AMOUNT:
                window = amount_window(mention)
                cents = via.amount_cents.value
                return None if window is None or cents is None else window.contains(cents)

    def _compatibility(
        self,
        request,
        clues,
        candidate,
        retrieval,
        occurrences,
        *,
        ignore_center=False,
        dismissed_fields=None,
    ):
        # Afirmações distintas são cumulativas. Alternativas do mesmo campo formam
        # uma disjunção. Evidência desconhecida mantém a hipótese aberta.
        outcomes = []
        alternatives = defaultdict(list)
        for mention in clues.material:
            if ignore_center and mention.field == Clue.COST_CENTER:
                continue
            values = []
            for via in occurrences:
                match = self._matches(request, mention, candidate, via, retrieval)
                if match is None and dismissed_fields:
                    origin = (via.source.file_id, via.source.position)
                    if _CLUE_FACTS.get(mention.field) in dismissed_fields.get(origin, ()):
                        continue
                values.append(match)
            hit = True if True in values else None if None in values else False
            if mention.status == MentionStatus.ALTERNATIVE:
                alternatives[mention.field].append(hit)
            elif mention.status == MentionStatus.AFFIRMED:
                outcomes.append(hit)
            else:
                renewed = mention.status == MentionStatus.CORRECTED and any(
                    other.field == mention.field
                    and protocol_key(other.literal) == protocol_key(mention.literal)
                    and other.status in (MentionStatus.AFFIRMED, MentionStatus.ALTERNATIVE)
                    for other in clues.material
                )
                if not renewed:
                    if True in values:
                        outcomes.append(False if all(v is True for v in values) else None)
                    else:
                        outcomes.append(None if None in values else True)
        for values in alternatives.values():
            outcomes.append(True if True in values else None if None in values else False)
        if False in outcomes:
            return Compat.INCOMPATIBLE
        return Compat.UNKNOWN if None in outcomes else Compat.COMPATIBLE

    def _refuted_with_prior_gaps(self, request, clues, candidate, retrieval, via, blockers):
        if not isinstance(via, SelectedVia) or via.disagreement:
            return False
        dismissed_fields = defaultdict(set)
        for issue in blockers:
            if "supplier_name" in issue.affected_fields or not _dismissible(
                issue, candidate, via.occurrence
            ):
                return False
            dismissed_fields[issue.source.file_id, issue.source.position].update(
                issue.affected_fields
            )
        for occurrence in candidate.occurrences:
            origin = (occurrence.source.file_id, occurrence.source.position)
            if occurrence.source.state == SourceState.QUARANTINED or any(
                not _present(getattr(occurrence, field))
                and field not in dismissed_fields.get(origin, ())
                for field in _VIA_FIELDS
            ):
                return False
        # Conserva todos os fatos conhecidos e o voto da via selecionada. Só uma
        # lacuna dispensável pode deixar de mascarar uma contradição demonstrada.
        return (
            self._compatibility(
                request,
                clues,
                candidate,
                retrieval,
                candidate.occurrences,
                ignore_center=True,
                dismissed_fields=dismissed_fields,
            )
            == Compat.INCOMPATIBLE
        )

    # --- IDP-06 -----------------------------------------------------------------------
    def verify(
        self, request: Request, interpretation: InterpretedRequest, retrieval: RetrievalResult
    ) -> IdentificationResult:
        clues = extract_clues(interpretation, request.requester.reference_at)
        base = {
            "request_id": request.request_id,
            "snapshot": retrieval.snapshot,
        }
        undetermined = EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED)

        def result(status, plausible=(), boundary=False, gaps=(), conflicts=(), leads=(), **extra):
            built = IdentificationResult(
                **base,
                status=status,
                plausible_candidate_ids=tuple(plausible),
                proven_boundary=boundary,
                effective_center=extra.pop("center", undetermined),
                gap_ids=tuple(dict.fromkeys(gaps)),
                conflict_ids=tuple(dict.fromkeys(conflicts)),
                leads=tuple(leads),
                **extra,
            )
            built.verify_against(retrieval)
            return built

        sufficient = self._sufficient(clues)
        if interpretation.intent != Intent.RECEIPT or not sufficient:
            return result(IdentificationStatus.INSUFFICIENT_INFORMATION)
        complete, failed_issue_ids = _coverage_state(retrieval)
        by_id = {i.issue_id: i for i in retrieval.issues}
        blockers_by_origin = defaultdict(set)
        blockers_by_scope = defaultdict(set)
        for issue in retrieval.issues:
            if issue.kind in _DEFECTS or issue.kind == IssueKind.MATERIAL_CONFLICT:
                if issue.source is not None:
                    blockers_by_origin[issue.source.file_id, issue.source.position].add(
                        issue.issue_id
                    )
                if issue.scope is not None:
                    blockers_by_scope[issue.scope].add(issue.issue_id)

        selections = {}

        def selection(candidate):
            key = candidate.candidate_id
            if key not in selections:
                try:
                    selections[key] = select_via(candidate, retrieval)
                except (_Defect, VerificationError) as error:
                    selections[key] = error
            return selections[key]

        # O backend já confrontou o auxiliar com o pedido e com as vias.
        # Ele não vira candidato identificado, mas seu defeito pode impedir a decisão.
        plausible = []
        for candidate in retrieval.candidates:
            if not candidate.protocol:
                continue
            compat = self._compatibility(
                request, clues, candidate, retrieval, candidate.occurrences, ignore_center=True
            )
            if compat == Compat.INCOMPATIBLE:
                continue
            if (
                compat == Compat.UNKNOWN
                and complete
                and len(candidate.occurrences) > 1
                and any(by_id[i].kind == IssueKind.INVALID_FIELD for i in candidate.issue_ids)
            ):
                blocker_ids = set(candidate.issue_ids)
                blocker_ids.update(blockers_by_scope.get(f"protocolo:{candidate.protocol}", ()))
                blocker_ids.update(blockers_by_scope.get(f"vinculo:{candidate.protocol}", ()))
                for occurrence in candidate.occurrences:
                    origin = (occurrence.source.file_id, occurrence.source.position)
                    blocker_ids.update(blockers_by_origin.get(origin, ()))
                blockers = (
                    by_id[i] for i in blocker_ids if by_id[i].kind != IssueKind.VERIFIED_DUPLICATE
                )
                if self._refuted_with_prior_gaps(
                    request, clues, candidate, retrieval, selection(candidate), blockers
                ):
                    continue
            plausible.append(candidate)
        # A corroboração distingue ambiguidade de defeito. Toda hipótese plausível é mantida.
        uncorroborated = len(plausible) >= 2 and not any(
            self._corroborated(request, clues, c, retrieval, selection) for c in plausible
        )
        plausible_ids = {c.candidate_id for c in plausible}
        own_vias = [o for c in plausible for o in c.occurrences]
        excluded = [
            c
            for c in retrieval.candidates
            if c.protocol
            and c.candidate_id not in plausible_ids
            and protocol_key(c.protocol) not in clues.protocols
            # Uma cópia potencialmente vinculada mantém a materialidade das lacunas da origem.
            and not any(_shared_facts(o, via) >= 2 for o in c.occurrences for via in own_vias)
        ]
        verified_duplicates = {
            source: candidate.protocol
            for candidate in plausible
            for source in verified_duplicate_sources(retrieval, candidate.protocol)
        }
        selected = selection(plausible[0]) if len(plausible) == 1 else None
        pre_via = selected.occurrence if isinstance(selected, SelectedVia) else None
        attached = {i for c in retrieval.candidates if c.protocol for i in c.issue_ids}
        dismissed = (
            {i for i in plausible[0].issue_ids if _dismissible(by_id[i], plausible[0], pre_via)}
            if pre_via is not None
            else set()
        )
        plausible_issues = {i for c in plausible for i in c.issue_ids} - dismissed
        requested_defects = {
            issue_id
            for candidate in retrieval.candidates
            if candidate.protocol and protocol_key(candidate.protocol) in clues.protocols
            for issue_id in candidate.issue_ids
        }
        relevant = [
            issue
            for issue in retrieval.issues
            if issue.issue_id not in dismissed
            and not _alien_fragment(issue, excluded)
            and (
                not (issue.scope or "").startswith("protocolo:")
                or not clues.protocols
                or protocol_key(issue.scope.removeprefix("protocolo:")) in clues.protocols
            )
            and not (
                issue.source in verified_duplicates
                and (
                    issue.kind == IssueKind.INVALID_FIELD
                    or (
                        issue.kind == IssueKind.UNPARSED_FRAGMENT
                        and (issue.affected_fields == ("protocol",) or issue.scope == "documental")
                    )
                )
            )
            and (
                issue.issue_id not in attached
                or issue.issue_id in plausible_issues
                or (
                    issue.kind == IssueKind.MATERIAL_CONFLICT
                    and issue.issue_id in requested_defects
                )
            )
        ]
        refuted = self._refuted_origins(request, clues, retrieval, excluded)
        relevant = [issue for issue in relevant if not _refuted_issue(issue, refuted)]
        gaps = [
            issue.issue_id
            for issue in relevant
            if issue.kind in _DEFECTS
            and not (
                issue.issue_id in plausible_issues
                and issue.kind == IssueKind.INVALID_FIELD
                and set(issue.affected_fields) <= {"cost_center", "supplier_name"}
            )
        ] + failed_issue_ids
        conflicts = [
            issue.issue_id for issue in relevant if issue.kind == IssueKind.MATERIAL_CONFLICT
        ]
        ids = [c.candidate_id for c in plausible]
        boundary = complete and not gaps and not conflicts
        leads = list(self._leads(clues, plausible, relevant))
        if not plausible:
            if boundary:
                return result(IdentificationStatus.CONCLUSIVE_ABSENCE, boundary=True)
            return result(
                IdentificationStatus.INCONCLUSIVE_DEFECT,
                gaps=gaps,
                conflicts=conflicts,
                leads=leads,
            )
        if len(plausible) >= 2:
            if (uncorroborated and (gaps or conflicts)) or any(
                issue.issue_id in gaps
                and issue.kind in (IssueKind.SOURCE_UNAVAILABLE, IssueKind.LOOKUP_FAILURE)
                for issue in relevant
            ):
                return result(
                    IdentificationStatus.INCONCLUSIVE_DEFECT, ids, False, gaps, conflicts, leads
                )
            return result(IdentificationStatus.AMBIGUOUS, ids, boundary, gaps, conflicts, leads)
        alternative_fields = {
            m.field for m in clues.material if m.status == MentionStatus.ALTERNATIVE
        }
        supplier_ambiguity = (
            not clues.protocols
            and {item.field for item in interpretation.ambiguities} == {Clue.SUPPLIER}
            and len(clues.suppliers) == 1
            and not alternative_fields
            and boundary
            and any(window.start == window.end for window in clues.dates)
            and any(window.low == window.high for window in clues.amounts)
        )
        if not boundary:
            if any(issue.kind == IssueKind.MATERIAL_CONFLICT for issue in relevant):
                leads.append(
                    InvestigationLead(
                        reason=InvestigationReason.OCCURRENCE_DISAGREEMENT,
                        evidence_ref=ids[0],
                    )
                )
            return result(
                IdentificationStatus.INCONCLUSIVE_DEFECT, ids, False, gaps, conflicts, leads
            )
        if supplier_ambiguity:
            alias = norm.name(clues.suppliers[0])
            supplier = pre_via.supplier_id.value if pre_via else None
            resolved = any(
                query.query == "investigacao_fornecedor"
                and not query.required
                and query.status == CoverageStatus.EXECUTED
                and ("supplier_name", alias) in {(p.name, p.value) for p in query.parameters}
                and ("supplier_id_equivalente", supplier)
                in {(p.name, p.value) for p in query.parameters}
                for query in retrieval.coverage
            )
            if not resolved:
                leads.append(
                    InvestigationLead(
                        reason=InvestigationReason.SUPPLIER_HYPOTHESES,
                        evidence_ref=f"mencao:fornecedor:{clues.suppliers[0]}",
                    )
                )
                return result(IdentificationStatus.INSUFFICIENT_INFORMATION, ids, leads=leads)
        elif len(alternative_fields) > 1 or (interpretation.ambiguities and not clues.protocols):
            return result(IdentificationStatus.INSUFFICIENT_INFORMATION, ids, leads=leads)
        candidate = plausible[0]
        if isinstance(selected, _Defect):
            return result(
                IdentificationStatus.INCONCLUSIVE_DEFECT, ids, False, selected.issue_ids, (), leads
            )
        if isinstance(selected, VerificationError):
            raise selected
        via = selected
        center = self.effective_center(candidate, via.occurrence, retrieval)
        selected_compat = self._compatibility(
            request, clues, candidate, retrieval, (via.occurrence,)
        )
        if selected_compat != Compat.COMPATIBLE:
            only_unresolved_center = (
                center.origin == CenterOrigin.UNDETERMINED
                and any(m.field == Clue.COST_CENTER for m in clues.material)
                and self._compatibility(
                    request,
                    clues,
                    candidate,
                    retrieval,
                    (via.occurrence,),
                    ignore_center=True,
                )
                == Compat.COMPATIBLE
            )
            if not only_unresolved_center:
                if selected_compat == Compat.INCOMPATIBLE and clues.protocols:
                    return result(IdentificationStatus.CONCLUSIVE_ABSENCE, boundary=True)
                return result(IdentificationStatus.INSUFFICIENT_INFORMATION, ids, leads=leads)
        if via.disagreement:
            leads.append(
                InvestigationLead(
                    reason=InvestigationReason.OCCURRENCE_DISAGREEMENT,
                    evidence_ref=candidate.candidate_id,
                )
            )
        return result(
            IdentificationStatus.IDENTIFIED,
            ids,
            True,
            leads=leads,
            center=center,
            selected_candidate_id=candidate.candidate_id,
            selected_occurrence_id=via.occurrence.occurrence_id,
        )

    def _refuted_origins(self, request, clues, retrieval, excluded):
        """Campos íntegros que contradizem o pedido em pagamentos excluídos e desvinculados."""
        refuted = defaultdict(set)
        for candidate in excluded:
            for occurrence in candidate.occurrences:
                if occurrence.source.state == SourceState.QUARANTINED or not _present(
                    occurrence.protocol
                ):
                    continue
                for mention in clues.material:
                    if mention.status != MentionStatus.AFFIRMED:
                        continue
                    if mention.field == Clue.SUPPLIER and mention.precision != Precision.EXACT:
                        continue
                    attribute = _CLUE_FACTS.get(mention.field)
                    if attribute is None or not _present(getattr(occurrence, attribute)):
                        continue
                    if self._matches(request, mention, candidate, occurrence, retrieval) is False:
                        origin = (occurrence.source.file_id, occurrence.source.position)
                        refuted[origin].add(attribute)
        return refuted

    def _corroborated(self, request, clues, candidate, retrieval, selection) -> bool:
        """A via selecionada confirma positivamente todas as pistas afirmadas do pedido."""
        via = selection(candidate)
        return (
            isinstance(via, SelectedVia)
            and not via.disagreement
            and self._compatibility(
                request, clues, candidate, retrieval, (via.occurrence,), ignore_center=True
            )
            == Compat.COMPATIBLE
        )

    @staticmethod
    def _sufficient(clues: Clues) -> bool:
        """Indício direto ou contexto que permite confrontar uma transação."""
        financial = bool(clues.dates or clues.amounts)
        return bool(
            clues.protocols or (clues.dates and clues.amounts) or (financial and clues.has_supplier)
        )

    @staticmethod
    def _leads(
        clues: Clues,
        plausible: list[PaymentCandidate],
        relevant: Iterable[DataIssue],
    ) -> Iterable[InvestigationLead]:
        suppliers = {
            o.supplier_id.value
            for c in plausible
            for o in c.occurrences
            if o.supplier_id.value is not None
        }
        if clues.supplier_alternatives or (len(plausible) >= 2 and len(suppliers) >= 2):
            yield InvestigationLead(
                reason=InvestigationReason.SUPPLIER_HYPOTHESES,
                evidence_ref=f"mencao:fornecedor:{(clues.suppliers or ['-'])[0]}",
            )
        if len(plausible) >= 2:
            yield InvestigationLead(
                reason=InvestigationReason.STRUCTURED_MATCH_CONFLICT,
                evidence_ref=plausible[0].candidate_id,
            )
        for issue in relevant:
            if issue.kind in _DEFECTS and issue.scope is not None:
                yield InvestigationLead(
                    reason=InvestigationReason.RELEVANT_COVERAGE_GAP, evidence_ref=issue.issue_id
                )
