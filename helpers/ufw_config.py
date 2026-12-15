"""Shared UFW rule identity and comment parsing."""

def split_rule_comment(tokens):
    """Separate the trailing UFW comment from the firewall rule."""
    if len(tokens) >= 2 and tokens[-2] == "comment":
        return tokens[:-2], tokens[-1]
    return tokens, None


def rule_identity(action, tokens):
    """Normalize equivalent simple UFW rule forms for comment reconciliation."""
    tokens = list(tokens)
    if tokens[:1] == ["in"]:
        tokens.pop(0)
    if tokens[:2] == ["from", "any"]:
        tokens = tokens[2:]
    if tokens[:3] in (["to", "any", "port"], ["to", "any", "app"]):
        tokens = tokens[3:]
    if len(tokens) == 3 and tokens[1] == "proto" and tokens[2] in ("tcp", "udp"):
        tokens = [tokens[0] + "/" + tokens[2]]
    if len(tokens) == 1 and tokens[0].lower() in {"cast", "kdeconnect", "localsend"}:
        tokens[0] = tokens[0].lower()
    return action.lower(), tuple(tokens)
