"""
Follows the robots.txt of a site, as described by RFC 9309.

The parser of the standard library stops at the first rule that matches and
does not know the wildcards, so it would allow pages that the site forbids.
"""

import re
from urllib.parse import quote, unquote, urlsplit


def _normal(path: str) -> str:
    """Same spelling for the same address: /caf%c3%a9 and /café are one page"""
    return quote(unquote(path), safe="/?&=+$*,:;@!'()~%#[]")


def _pattern(path: str):
    """Turns the path of a rule into a regular expression: * is anything, a final $ is the end"""
    end = path.endswith("$")
    pieces = map(re.escape, _normal(path[:-1] if end else path).split("*"))
    return re.compile(".*".join(pieces) + ("$" if end else ""), re.S)


class RobotRules:
    """The rules of one site for one robot"""

    def __init__(self, text: str, robot: str):
        """
        Args:
            text: Content of robots.txt ("" if the site has none)
            robot: Name of this robot; its own rules replace the general ones
        """
        self.crawl_delay = 0.0
        self._rules = []  # (length of the path, allowed, pattern)

        groups = {}  # name of the robot -> its lines
        names, in_rules = [], True
        for line in text.lstrip("\ufeff").splitlines():
            field, colon, value = line.split("#")[0].partition(":")
            field, value = field.strip().lower(), value.strip()
            if not colon:
                continue
            if field in ("user-agent", "useragent"):
                if in_rules:
                    names, in_rules = [], False  # a new group starts here
                names.append(value.split("/")[0].strip().lower())
                groups.setdefault(names[-1], [])
            elif field in ("allow", "disallow", "crawl-delay"):
                in_rules = True
                for name in names:
                    groups[name].append((field, value))

        for field, value in groups.get(robot.lower(), groups.get("*", [])):
            if field == "crawl-delay":
                try:
                    self.crawl_delay = max(self.crawl_delay, float(value.replace(",", ".")))
                except ValueError:
                    pass
            elif value:  # an empty Disallow forbids nothing
                self._rules.append((len(value), field == "allow", _pattern(value)))

    def allows(self, url: str) -> bool:
        """The most precise rule wins, and Allow wins if two are equal"""
        parts = urlsplit(url)
        path = _normal((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        if path == "/robots.txt":
            return True
        matching = [(length, allowed) for length, allowed, pattern in self._rules if pattern.match(path)]
        return max(matching)[1] if matching else True
