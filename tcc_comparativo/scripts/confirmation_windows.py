"""Binning de confirmações monotônicas; não infere cobertura de coleta."""

NANO = 1_000_000_000


def confirmation_windows(start_ns, generation_end_ns, observation_end_ns, confirmations):
    """Retorna janelas semifechadas comuns, separadas na transição de fase.

    confirmations mapeia abordagem para lista de instantes; None significa coleta
    ausente ou inválida e produz contagem e taxa nulas (não zeros).
    O chamador deve validar relógio e completude antes de fornecer uma lista.
    """
    if not (0 <= start_ns < generation_end_ns <= observation_end_ns):
        raise ValueError("Marcos temporais ausentes ou fora de ordem")
    for values in confirmations.values():
        if values is not None and any(t < start_ns or t >= observation_end_ns for t in values):
            raise ValueError("Confirmação fora da janela observada")
    ordered = {key: None if values is None else sorted(values)
               for key, values in confirmations.items()}
    indices = {key: 0 for key in ordered}
    rows = []
    for phase, phase_start, phase_end in (("geracao", start_ns, generation_end_ns),
                                           ("drenagem", generation_end_ns, observation_end_ns)):
        left = phase_start
        while left < phase_end:
            right = min(left + NANO, phase_end)
            duration = (right - left) / NANO
            row = {"phase": phase, "start_ns": left, "end_ns": right,
                   "duration_s": duration, "partial": duration < 1}
            for key, values in ordered.items():
                if values is None:
                    row[key + "_count"] = row[key + "_per_s"] = None
                    continue
                begin = indices[key]
                while indices[key] < len(values) and values[indices[key]] < right:
                    indices[key] += 1
                count = indices[key] - begin
                row[key + "_count"] = count
                row[key + "_per_s"] = count / duration
            rows.append(row)
            left = right
    return rows
