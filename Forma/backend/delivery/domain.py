from shared.contracts import Problem

STEPS = ("new", "accepted", "handed", "transit", "delivered")


def next_status(current, seq, status):
    if seq <= current:
        return False
    if seq != current + 1 or STEPS[seq] != status:
        raise Problem(
            409, "Ожидается пропущенный статус. История будет запрошена у перевозчика"
        )
    return True
