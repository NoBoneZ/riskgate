from base.constants import SEVERITY, Decision


def most_severe(*decisions):
    return max(decisions, key=SEVERITY.index)


def rules_decision(rule_hits):
    return most_severe(Decision.APPROVE, *(hit.action for hit in rule_hits))


def final_decision(by_rules, by_model):
    # no model answer -> rules decide alone (fail open)
    if by_model is None:
        return by_rules
    return most_severe(by_rules, by_model)
