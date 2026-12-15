"""Verificador determinístico IDP-06, centro efetivo R1 e seleção de via QDD-05.

Consome apenas ``Request``, ``InterpretedRequest`` e ``RetrievalResult``. Não consulta
dados nem usa confiança do modelo. Lacunas que não podem ser expressas no contrato (defeito
ou conflito sem registro de ``DataIssue``) interrompem com ``VerificationError``: o fluxo
trata como escalonamento com o motivo indicado, nunca como envio.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from olx_finance.agent.temporal import parse_money, resolve_date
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
from olx_finance.data.linkage import material_link

from .clues import Clues, Compat, amount_window, extract_clues, protocol_key
from .directory import OrgDirectory, normalize_center

CRITICAL_FIELDS = ("protocol", "supplier_id", "payment_date", "amount_cents")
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
        _present(getattr(occurrence, name)) for name in (*CRITICAL_FIELDS, "copy_number")
    )


def _completeness(occurrence: PaymentOccurrence) -> int:
    names = (*CRITICAL_FIELDS, "cost_center", "copy_number")
    return sum(_present(getattr(occurrence, name)) for name in names)


def _issue_relevant(issue: DataIssue, clues: Clues) -> bool:
    """Escopo conhecido usa protocolo:<protocolo>; legado e desconhecido ficam abertos."""
    key, _, value = (issue.scope or "").partition(":")
    if key not in (Clue.PROTOCOL.value, "vinculo") or not value:
        return True
    token = protocol_key(value)
    return (not clues.protocols or token in clues.protocols) and (
        token not in clues.excluded_protocols or token in clues.protocols
    )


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
        if query.query == "investigacao_lacunas"
        and not query.required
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
    issues = {i.issue_id: i for i in retrieval.issues}
    registered = [issues[i] for i in candidate.issue_ids if i in issues]
    if not valid or unknown_via:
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


_DEFECTS = {
    IssueKind.SOURCE_UNAVAILABLE,
    IssueKind.INVALID_FIELD,
    IssueKind.UNPARSED_FRAGMENT,
    IssueKind.LOOKUP_FAILURE,
}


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
                return None if window is None or day is None else window.contains(day)
            case Clue.AMOUNT:
                window = amount_window(mention)
                cents = via.amount_cents.value
                return None if window is None or cents is None else window.contains(cents)

    def _compatibility(
        self, request, clues, candidate, retrieval, occurrences, *, ignore_center=False
    ):
        # Afirmações distintas são cumulativas. Alternativas do mesmo campo formam
        # uma disjunção. Evidência desconhecida mantém a hipótese aberta.
        outcomes = []
        alternatives = defaultdict(list)
        for mention in clues.material:
            if ignore_center and mention.field == Clue.COST_CENTER:
                continue
            values = [
                self._matches(request, mention, candidate, via, retrieval) for via in occurrences
            ]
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

    # --- IDP-06 -----------------------------------------------------------------------
    def verify(
        self, request: Request, interpretation: InterpretedRequest, retrieval: RetrievalResult
    ) -> IdentificationResult:
        clues = extract_clues(interpretation, request.requester.reference_at)
        initial_class = self.initial_class(request, interpretation)
        base = {
            "request_id": request.request_id,
            "snapshot": retrieval.snapshot,
            "initial_class": initial_class,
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
        plausible = [
            c
            for c in retrieval.candidates
            if self._compatibility(request, clues, c, retrieval, c.occurrences)
            != Compat.INCOMPATIBLE
        ]
        # Auxiliares jamais comprovam identidade. Verificar a ligação ao pagamento
        # independentemente da compatibilidade do registro auxiliar com o pedido.
        known_plausible = [c for c in plausible if c.protocol]
        verified_duplicates = {
            source: c.protocol
            for c in known_plausible
            for source in verified_duplicate_sources(retrieval, c.protocol)
        }
        unresolved_aux = [
            c
            for c in retrieval.candidates
            if not c.protocol
            and c.occurrences[0].source not in verified_duplicates
            and (
                c in plausible
                or any(
                    material_link(aux, via)
                    for same in known_plausible
                    for via in same.occurrences
                    for aux in c.occurrences
                )
            )
        ]
        for item in unresolved_aux:
            if not item.issue_ids:
                raise VerificationError(DecisionReason.QUALITY, "auxiliar sem defeito registrado")
        # A incerteza interna de um auxiliar não é uma ambiguidade entre vias
        # confirmadas. Seu defeito fica explícito no resultado do verificador.
        plausible = known_plausible
        pre_via = None
        if len(plausible) == 1:
            try:
                pre_via = select_via(plausible[0], retrieval).occurrence
            except _Defect, VerificationError:
                pre_via = None
        attached = {i for c in retrieval.candidates for i in c.issue_ids}
        by_id = {i.issue_id: i for i in retrieval.issues}
        dismissed = (
            {i for i in plausible[0].issue_ids if _dismissible(by_id[i], plausible[0], pre_via)}
            if pre_via is not None
            else set()
        )
        plausible_issues = {i for c in plausible for i in c.issue_ids} - dismissed
        # Um conflito material de protocolo explicitamente pedido continua relevante
        # mesmo quando um dos indícios de conteúdo refuta todas as suas vias.
        relevant = [
            i
            for i in retrieval.issues
            if i.issue_id not in dismissed
            and not (
                i.source in verified_duplicates
                and i.affected_fields == ("protocol",)
                and (
                    i.kind == IssueKind.INVALID_FIELD
                    or (
                        i.kind == IssueKind.UNPARSED_FRAGMENT
                        and i.scope == f"vinculo:{verified_duplicates[i.source]}"
                    )
                )
            )
            and _issue_relevant(i, clues)
            and (
                i.issue_id not in attached
                or i.issue_id in plausible_issues
                or (i.kind == IssueKind.MATERIAL_CONFLICT and bool(clues.protocols))
            )
        ]
        gaps = (
            [i.issue_id for i in relevant if i.kind in _DEFECTS]
            + failed_issue_ids
            + [i for c in unresolved_aux for i in c.issue_ids]
        )
        conflicts = [i.issue_id for i in relevant if i.kind == IssueKind.MATERIAL_CONFLICT]
        residual = tuple(i.issue_id for i in relevant if i.kind == IssueKind.HISTORICAL_UNCERTAINTY)
        if residual and not (
            len(plausible) == 1
            and self._strong_for_residual(request, clues, plausible[0], retrieval)
        ):
            gaps.extend(residual)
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
            if any(
                issue_id not in attached
                and by_id[issue_id].scope is None
                and by_id[issue_id].kind
                in (
                    IssueKind.UNPARSED_FRAGMENT,
                    IssueKind.SOURCE_UNAVAILABLE,
                    IssueKind.LOOKUP_FAILURE,
                )
                for issue_id in gaps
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
            and self._strong_for_residual(
                request, clues, plausible[0], retrieval, exclude_supplier=True
            )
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
        try:
            via = select_via(candidate, retrieval)
        except _Defect as defect:
            return result(
                IdentificationStatus.INCONCLUSIVE_DEFECT, ids, False, defect.issue_ids, (), leads
            )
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
            residual_ids=residual,
        )

    def _strong_for_residual(self, request, clues, candidate, retrieval, *, exclude_supplier=False):
        if not candidate.protocol:
            return False
        try:
            via = select_via(candidate, retrieval).occurrence
        except VerificationError, _Defect:
            return False
        exact = tuple(
            mention
            for mention in clues.material
            if mention.status == MentionStatus.AFFIRMED
            and mention.precision in (Precision.EXACT, Precision.RELATIVE)
            and self._matches(request, mention, candidate, via, retrieval) is True
        )
        for mention in exact:
            if mention.field == Clue.PROTOCOL and mention.precision == Precision.EXACT:
                try:
                    if norm.protocol(mention.literal) == candidate.protocol:
                        return True
                except ValueError:
                    pass
        criteria = []
        fields = set()
        for mention in exact:
            field = mention.field
            if field == Clue.DATE:
                window = resolve_date(mention.literal, request.requester.reference_at)
                if window is None or window.start != window.end:
                    continue
            elif field == Clue.SUPPLIER:
                if self.directory.exact_supplier(mention.literal) != via.supplier_id.value:
                    continue
            elif field == Clue.AMOUNT:
                money = parse_money(mention.literal)
                if money is None or money.tolerance_cents:
                    continue
            elif field != Clue.TAX_ID:
                continue
            dimension = Clue.SUPPLIER if field == Clue.TAX_ID else field
            if exclude_supplier and dimension == Clue.SUPPLIER:
                continue
            fields.add(dimension)
            criteria.append(mention)
        financial_signature = {Clue.DATE, Clue.AMOUNT} <= fields
        corroborated_supplier = Clue.SUPPLIER in fields and bool(fields & {Clue.DATE, Clue.AMOUNT})
        return (financial_signature or corroborated_supplier) and all(
            other.candidate_id == candidate.candidate_id
            or not other.protocol
            or any(
                all(
                    self._matches(request, mention, other, item, retrieval) is False
                    for item in other.occurrences
                )
                for mention in criteria
            )
            for other in retrieval.candidates
        )

    def initial_class(self, request, interpretation):
        """Força inicial é registrada sem consultar ou promover o pagamento encontrado."""
        if interpretation.intent != Intent.RECEIPT:
            return "C"
        ambiguous = {item.field for item in interpretation.ambiguities}
        active = [
            item
            for item in interpretation.mentions
            if item.status in (MentionStatus.AFFIRMED, MentionStatus.ALTERNATIVE)
        ]
        exact = {
            item.field: item.literal
            for item in active
            if item.status == MentionStatus.AFFIRMED
            and item.precision == Precision.EXACT
            and item.field not in ambiguous
            and sum(other.field == item.field for other in active) == 1
        }
        if Clue.PROTOCOL in exact:
            try:
                norm.protocol(exact[Clue.PROTOCOL])
                return "A"
            except ValueError:
                return "C"
        try:
            tax = norm.tax_id(exact[Clue.TAX_ID]) if Clue.TAX_ID in exact else None
        except ValueError:
            return "C"
        if Clue.SUPPLIER in exact:
            supplier = self.directory.exact_supplier(exact[Clue.SUPPLIER])
            if not supplier or tax not in (None, supplier):
                return "C"
            tax = supplier
        if (
            not tax
            or self.directory.exact_supplier(tax) != tax
            or Clue.DATE not in exact
            or Clue.AMOUNT not in exact
        ):
            return "C"
        day = resolve_date(exact[Clue.DATE], request.requester.reference_at)
        value = parse_money(exact[Clue.AMOUNT])
        return "B" if day and day.start == day.end and value and not value.tolerance_cents else "C"

    @staticmethod
    def _sufficient(clues: Clues) -> bool:
        """Indício direto ou contexto que permite confrontar uma transação."""
        financial = bool(clues.dates or clues.amounts)
        return bool(
            clues.protocols
            or (clues.dates and clues.amounts)
            or (financial and (clues.has_supplier or clues.centers))
            or (clues.has_supplier and clues.centers)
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
