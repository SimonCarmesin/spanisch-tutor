"""Themenkatalog des Satztrainers pro Sprachniveau (ADR-15).

Ein fester Katalog statt frei benannter Themen: Nur so lassen sich Ergebnisse zuverlässig pro
Thema zusammenzählen und gewichten. Die Themen sind die stabilen Schlüssel aus ErrorCategory.
Jedes Niveau enthält die Themen der Niveaus darunter, damit Gelerntes weiter vorkommt.
"""

from types import MappingProxyType

from tutor.domain import CefrLevel
from tutor.domain import ErrorCategory as C

_A1 = (C.PRESENTE, C.SER_ESTAR, C.ARTICULOS_GENERO, C.CONCORDANCIA, C.PREPOSICIONES, C.VOCABULARIO)
_A2 = (
    *_A1,
    C.PRETERITO_PERFECTO,
    C.PRETERITO_INDEFINIDO,
    C.PRETERITO_IMPERFECTO,
    C.FUTURO,
    C.IMPERATIVO,
    C.PRONOMBRES,
)
_B1 = (*_A2, C.CONDICIONAL, C.SUBJUNTIVO, C.ORDEN_PALABRAS)

# Unveränderlich, damit niemand den Katalog zur Laufzeit verbiegt
TOPICS_BY_LEVEL: MappingProxyType[CefrLevel, tuple[C, ...]] = MappingProxyType(
    {
        CefrLevel.A1: _A1,
        CefrLevel.A2: _A2,
        CefrLevel.B1: _B1,
        CefrLevel.B2: _B1,
        CefrLevel.C1: _B1,
        CefrLevel.C2: _B1,
    }
)


def topics_for(level: CefrLevel) -> tuple[C, ...]:
    return TOPICS_BY_LEVEL[level]
