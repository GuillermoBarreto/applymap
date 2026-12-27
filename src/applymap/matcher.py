"""Deterministic skill matching between a job posting and a user profile.

No API calls here: this runs fully offline using token-based matching.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, List, Set, Tuple

# Common tech tokens applymap can recognize in a posting. Matches are
# token-based, so "React" matches "react" but not "reactive". Hyphenated
# spellings (e.g. "rest-api") are covered by SKILL_ALIASES below; the
# tokenizer keeps hyphens inside tokens.
SKILL_TOKENS = {
    "python", "typescript", "javascript", "java", "go", "rust", "c#", "c++",
    "sql", "postgres", "postgresql", "mysql", "sqlite", "mongodb", "redis",
    "react", "react-native", "next.js", "nextjs", "node", "node.js", "django",
    "flask", "fastapi", "spring", "spring boot", "angular", "vue", "tailwind",
    "docker", "kubernetes", "k8s", "terraform", "aws", "gcp", "azure",
    "git", "github", "ci/cd", "github actions", "jenkins", "linux",
    "bash", "rest", "rest-api", "graphql", "openapi", "jwt", "oauth",
    "pytest", "jest", "junit", "selenium", "playwright",
    "machine learning", "deep learning", "nlp", "llm", "rag",
    "pandas", "numpy", "scikit-learn", "tensorflow", "pytorch",
    "agile", "scrum", "jira",
    "kafka", "rabbitmq", "elasticsearch", "opensearch",
    "s3", "ec2", "lambda", "dynamodb",
    "firebase", "supabase", "vite", "express", "nestjs",
    "html", "css",
    # Mobile / frontend / data stacks that show up in real postings.
    "flutter", "dart", "svelte", "nuxt", "prisma", "airflow", "dbt",
    # Languages and tools that show up in real postings but were missed.
    "ruby", "rails", "php", "swift", "kotlin", "figma",
    # Frequently-requested in infra/devops postings but previously missed.
    "microservices", "websockets", "devops", "serverless", "unix",
    "powershell", "gradle", "maven", "helm",
    # Infra and testing tools that show up in real postings.
    "ansible", "nginx", "prometheus", "grafana", "cypress",
    # Multi-word stack name that shows up constantly in infra postings.
    "docker compose",
    # Data-stack tools that show up constantly in data-engineering and
    # analytics postings but were missed entirely.
    "spark", "snowflake", "databricks", "tableau", "looker", "sagemaker",
    "power bi",
    # Backend and data tools that show up constantly in backend and
    # data postings but were missed entirely.
    "grpc", "celery", "bigquery", "redshift", "jupyter",
    # Languages, platforms and tools that show up constantly in postings
    # but were missed entirely.
    "scala", "perl", "lua", "elixir", "erlang", "clojure", "haskell",
    "solidity", "matlab", "gitlab", "bitbucket", "circleci", "confluence",
    "slack", "excel", "redux", "sass", "bootstrap", "hadoop", "cassandra",
    "neo4j", "firestore", "sqlalchemy", "langchain", "huggingface",
    "opencv", "mlflow", "apache", "windows", "android", "ios",
    "wordpress", "shopify", "unity", "puppet", "datadog", "sentry",
    # API tooling, AWS services, data tools, and frameworks that show
    # up constantly in postings but were missed entirely.
    "postman", "eks", "ecs", "rds", "sqs", "sns", "cloudformation",
    "cloudwatch", "flink", "hive", "presto", "trino", "clickhouse",
    "duckdb", "polars", "storybook", "webpack", "eslint", "hibernate",
    "jpa", "micronaut", "quarkus", "deno", "bun", "argocd", "istio",
    "consul", "vault", "splunk", "new relic", "saml", "ldap", "sso",
    # Data formats, protocols, and practices postings name constantly
    # but the vocabulary missed entirely: a posting asking for JSON
    # APIs or TDD scored on whatever else it happened to mention.
    "json", "xml", "yaml", "soap", "tdd", "macos",
    # The .NET stack: a "C# and .NET" posting only ever matched the C#.
    ".net",
}


# Alternate names that should count as the same skill on both sides of a
# match, e.g. a posting asking for "k8s" matches a profile listing
# "kubernetes". Canonical forms are members of SKILL_TOKENS.
SKILL_ALIASES = {
    "k8s": "kubernetes",
    "js": "javascript",
    "ts": "typescript",
    "postgres": "postgresql",
    "node.js": "node",
    "node-js": "node",
    # Space spellings of the framework-plus-JS names: "Node JS" in a
    # posting already matched "node" through the token, but a profile
    # listing "node js" never resolved, so it scored 0.
    "node js": "node",
    "react js": "react",
    "vue js": "vue",
    "angular js": "angular",
    "next.js": "nextjs",
    "next-js": "nextjs",
    "scikit learn": "scikit-learn",
    "machine-learning": "machine learning",
    "deep-learning": "deep learning",
    "rest-api": "rest",
    # Space spelling of the API style: "REST API" in a posting already
    # matched through the gated "REST" token, but a profile listing
    # "rest api" never resolved.
    "rest api": "rest",
    "ci-cd": "ci/cd",
    "open-api": "openapi",
    # Space spelling: "Open API" in a posting matched nothing at all,
    # so even a profile listing "openapi" scored no requirements.
    "open api": "openapi",
    "ci cd": "ci/cd",
    # Space spellings common in real postings: "React Native" and "Next JS"
    # used to resolve to "react" / nothing, so a profile listing
    # "react-native" missed those postings entirely.
    "react native": "react-native",
    "next js": "nextjs",
    "golang": "go",
    # Fused spellings common in postings: "NodeJS developer".
    "nodejs": "node",
    "reactjs": "react",
    "vuejs": "vue",
    # Fused spellings that extracted nothing (issue #102):
    # "AngularJS" and "NuxtJS" are single tokens, so the bare
    # "angular" / "nuxt" tokens never matched them.
    "angularjs": "angular",
    "nuxtjs": "nuxt",
    # Alternate spellings common in real postings.
    "restful": "rest",
    "websocket": "websockets",
    "microservice": "microservices",
    # Split spellings of the same two skills: "micro-services" /
    # "micro services" and "web sockets" / "web-sockets" extracted
    # nothing. Phrase matching reads hyphens as spaces, so the
    # space forms cover hyphenated postings; the hyphenated aliases
    # are for a profile listing them, which canonicalize() does not
    # split. Singular split forms ride along with the singular
    # fused aliases above.
    "micro services": "microservices",
    "micro-services": "microservices",
    "micro service": "microservices",
    "micro-service": "microservices",
    "web sockets": "websockets",
    "web-sockets": "websockets",
    "web socket": "websockets",
    "web-socket": "websockets",
    # Split spellings of three more fused names: "Mongo DB",
    # "Elastic Search" and "Power Shell" extracted nothing. Same
    # shape as above — space forms cover hyphenated postings, the
    # hyphenated aliases cover a profile listing them.
    "mongo db": "mongodb",
    "mongo-db": "mongodb",
    # Same split shape: "Dynamo DB" extracted nothing.
    "dynamo db": "dynamodb",
    "dynamo-db": "dynamodb",
    # "Duck DB" split the same way and extracted nothing.
    "duck db": "duckdb",
    "duck-db": "duckdb",
    # And "Big Query" extracted nothing either.
    "big query": "bigquery",
    "big-query": "bigquery",
    "elastic search": "elasticsearch",
    "elastic-search": "elasticsearch",
    # Same split shape: "Open Search" extracted nothing.
    "open search": "opensearch",
    "open-search": "opensearch",
    "power shell": "powershell",
    "power-shell": "powershell",
    # Split spellings of the two script languages: "Type Script"
    # extracted nothing and "Java Script" extracted java, the
    # wrong language entirely (see _COMPONENT_ABSORBED_BY for the
    # java half). Hyphenated aliases cover profile listings.
    "java script": "javascript",
    "java-script": "javascript",
    "type script": "typescript",
    "type-script": "typescript",
    # Split spellings of two more fused names: "Git Hub" extracted
    # git and "Circle CI" extracted ci/cd (the bare-CI alias), the
    # wrong skill both times (see _COMPONENT_ABSORBED_BY). The
    # Actions feature splits the same way. Hyphenated aliases
    # cover profile listings.
    "git hub": "github",
    "git-hub": "github",
    "git hub actions": "github actions",
    "git-hub-actions": "github actions",
    "circle ci": "circleci",
    "circle-ci": "circleci",
    # Same split shape for the other two hosts: "Git Lab"
    # extracted git and "Bit Bucket" extracted nothing.
    "git lab": "gitlab",
    "git-lab": "gitlab",
    "bit bucket": "bitbucket",
    "bit-bucket": "bitbucket",
    # Split database names: "Postgre SQL" and "My SQL" both
    # extracted sql, never the database itself (see
    # _COMPONENT_ABSORBED_BY for the sql half).
    "postgre sql": "postgresql",
    "postgre-sql": "postgresql",
    "my sql": "mysql",
    "my-sql": "mysql",
    # "SQL Lite" extracted sql, never sqlite (absorbed entry
    # below covers the sql half).
    "sql lite": "sqlite",
    "sql-lite": "sqlite",
    # "Nest JS" extracted javascript through the bare js alias;
    # it names the framework, like "Next JS" names nextjs.
    "nest js": "nestjs",
    "nest-js": "nestjs",
    # Same shape, one framework over: "Express JS" extracted
    # express plus javascript, and fused "ExpressJS" nothing.
    "express js": "express",
    "express-js": "express",
    "expressjs": "express",
    # Dotted framework spellings: the tokenizer keeps "react.js" as one
    # token, so it never matched the bare "react" token before.
    "react.js": "react",
    "vue.js": "vue",
    "angular.js": "angular",
    "nuxt.js": "nuxt",
    "express.js": "express",
    "docker-compose": "docker compose",
    # Fused framework spellings: "TailwindCSS" in a posting is one token,
    # so the bare "tailwind" token never matched it.
    "tailwindcss": "tailwind",
    "tailwind-css": "tailwind",
    # Data-stack spellings: "Apache Spark" and "PowerBI" in a posting
    # must resolve to the same skills as "spark" and "power bi". The
    # hyphenated spellings ("Apache-Spark", "Power-BI") are the same
    # skills, and a profile listing them never resolved either.
    "apache spark": "spark",
    "apache-spark": "spark",
    # Split spelling: "Data Bricks" extracted nothing.
    "data bricks": "databricks",
    "data-bricks": "databricks",
    # And "Snow Flake" extracted nothing either.
    "snow flake": "snowflake",
    "snow-flake": "snowflake",
    "powerbi": "power bi",
    "power-bi": "power bi",
    # Fused spellings common in postings: "SpringBoot" and
    # "ReactNative" are single tokens, so the bare skill never matched.
    "springboot": "spring boot",
    # Hyphenated spelling: "Spring-Boot" in a posting already matched,
    # but a profile listing "spring-boot" never resolved.
    "spring-boot": "spring boot",
    "reactnative": "react-native",
    # Versioned spelling: "OAuth2" in a posting tokenizes as "oauth2",
    # which never matched the bare "oauth" token.
    "oauth2": "oauth",
    # Space spelling: "Hugging Face" in a posting is two words, the
    # token is one. The hyphenated spelling ("Hugging-Face") is the
    # same skill, and a profile listing it never resolved either.
    "hugging face": "huggingface",
    "hugging-face": "huggingface",
    # Hyphenated spelling: "GitHub-Actions" in a posting already
    # matched through the phrase, but a profile listing
    # "github-actions" never resolved.
    "github-actions": "github actions",
    # Swagger is the tooling for OpenAPI: a posting asking for one
    # means the other, so they resolve to the same skill.
    "swagger": "openapi",
    # Space spelling: "Argo CD" in a posting is two words, the token
    # is one. The hyphenated spelling ("Argo-CD") is the same skill,
    # and a profile listing it never resolved either.
    "argo cd": "argocd",
    "argo-cd": "argocd",
    # Space spelling: "Cloud Formation" in a posting is two words,
    # the token is one.
    "cloud formation": "cloudformation",
    # Same split shape: "Cloud Watch" extracted nothing.
    "cloud watch": "cloudwatch",
    "cloud-watch": "cloudwatch",
    # .NET spellings: "ASP.NET" is one token, "dotnet" is one token,
    # and "Dot Net" is two words — all the same stack as ".NET".
    # The space spellings "ASP NET" and "C Sharp" extracted nothing
    # (issue #100): postings that spell the symbols out scored as
    # asking for no skills, and a profile listing them never matched.
    "asp.net": ".net",
    "asp net": ".net",
    "dotnet": ".net",
    "dot net": ".net",
    "c sharp": "c#",
    # Space spelling: "Mac OS" is two words for the same platform as
    # "macOS", and a profile listing it never resolved either.
    "mac os": "macos",
    # "MSSQL" is SQL Server: the same skill as "sql", the way
    # "postgres" is "postgresql".
    "mssql": "sql",
    # Bare "CI" ("CI pipelines") is the same practice as "CI/CD": the
    # token "ci/cd" never splits into "ci" on its own.
    "ci": "ci/cd",
    # The clouds spelled out: "Amazon Web Services, Google Cloud
    # Platform, Microsoft Azure" used to find only azure, so a posting
    # asking for AWS/GCP in full scored as asking for neither.
    "amazon web services": "aws",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "microsoft azure": "azure",
    # The framework's full name: "Ruby on Rails" used to extract only
    # ruby, so a profile listing rails scored 0 on the postings that
    # ask for it by its full name.
    "ruby on rails": "rails",
    # The spec name for the language: "ECMAScript 2022" and "ES6
    # modules" extracted nothing, so those postings scored as asking
    # for no skills at all (issue #98). The yearly spellings
    # (ES2015, ES2025, ...) resolve by pattern in canonicalize()
    # instead of being listed here: the list stopped at es2024, so
    # every new edition extracted nothing until someone edited it
    # (issue #104).
    "ecmascript": "javascript",
    "es6": "javascript",
}


# A yearly ECMAScript edition ("es2025") is javascript. Yearly
# naming started with ES2015; the upper bound keeps lookalikes and
# far-future years ("es2100", "es9999") from counting as a skill
# nobody can have yet, while covering every edition a real posting
# will name for decades.
_ES_YEAR = re.compile(r"es(\d{4})")


def _is_es_year_spelling(token: str) -> bool:
    match = _ES_YEAR.fullmatch(token)
    return match is not None and 2015 <= int(match.group(1)) <= 2099


def canonicalize(skill: str) -> str:
    """Map a skill to its canonical form, resolving aliases."""
    if not isinstance(skill, str):
        # A non-string skill (None, a list from a sloppy profile) used to
        # die deep inside .strip() with an AttributeError that blamed
        # nothing. Fail at the boundary with the actual problem instead.
        raise TypeError(f"skill must be a string, got {type(skill).__name__}")
    # Collapse runs of whitespace (a profile listing "spring  boot" or
    # a name pasted with a tab) and read underscores as the spaces
    # they stand in for ("machine_learning" is "machine learning"),
    # so those spellings resolve like the plain one.
    key = " ".join(skill.strip().lower().replace("_", " ").split())
    if _is_es_year_spelling(key):
        return "javascript"
    return SKILL_ALIASES.get(key, key)


# A trailing version number on a token ("python3", "c++17", "vue3") is
# still the same skill: postings constantly write "Python3" or "C++17",
# and the bare token never matched those spellings.
_VERSION_SUFFIX = re.compile(r"^(.*?)(\d+(?:\.\d+)*)$")


def _version_base(token: str) -> str | None:
    """The skill a version-suffixed token names, or None.

    Only strips when the remainder is a known skill ("python3" ->
    "python"); "s3" stays "s3" because "s" is not a skill, and "ec2"
    stays "ec2" for the same reason.
    """
    match = _VERSION_SUFFIX.match(token)
    if match is None:
        return None
    base = match.group(1)
    if base and canonicalize(base) in SKILL_TOKENS:
        return canonicalize(base)
    return None


def _split_compound(token: str) -> List[str]:
    """Slash-, hyphen-, and plus-separated parts of a token, minus the token itself.

    "python/java" -> ["python", "java"]; "python-based" -> ["python",
    "based"]; "python+java" -> ["python", "java"]; "node.js" -> []
    (nothing to split). A skill joined to another word is one token, so
    the bare skill never matched: the parts name skills too. The plus
    split skips "++", so "c++" survives as a part ("c/c++" still names
    "c++") instead of being shredded into "c".
    """
    return [p for p in re.split(r"[/-]|(?<!\+)\+(?!\+)", token)
            if p and p != token]


def match_key(skill: str) -> str:
    """The skill a spelling matches as, resolving aliases and versions.

    A versioned spelling ("python3") matches as the bare skill
    ("python", issue #68), so checks asking "is this a known skill" or
    "are these the same skill" must use this, not canonicalize() alone:
    canonicalize("python3") is "python3", which is not a skill on its
    own.
    """
    canon = canonicalize(skill)
    return _version_base(canon) or canon


# A few SKILL_TOKENS are also ordinary English words. Bare "go" and
# "rest" count as skills only in tech-ish spellings — "Go"/"GO" for the
# language, "REST" for the API style (issue #6). Unambiguous surface
# forms (golang, restful, rest-api) are not gated: they match on their
# own via the normal token/alias scan.
_CASE_SENSITIVE_SKILLS = {
    "go": re.compile(r"\bGo\b|\bGO\b"),
    "rest": re.compile(r"\bREST\b"),
}


def tokenize(text: str) -> Set[str]:
    """Lowercase alphanumeric-ish tokens of the given text."""
    return set(re.findall(r"[a-z0-9][a-z0-9+#./\-]*", text.lower()))


# Characters the tokenizer keeps inside a token (see tokenize). A
# multi-word skill phrase must not touch one of these on either side —
# otherwise "spring bootcamp" would report "spring boot" (issue #13).
_TOKEN_CHAR = r"[a-z0-9+#./-]"


@lru_cache(maxsize=None)
def _phrase_pattern(phrase: str) -> "re.Pattern":
    """Regex matching phrase as a standalone phrase, not a substring.

    A trailing run of dots is sentence punctuation, not part of the
    token: "spring boot." and "React.js." match, while a dot followed
    by a token character ("spring boot.js", "react.jsx") still blocks
    the match (issue #43).

    Cached: ranking a posting reuses the same phrases for every skill
    check, and recompiling ~200 patterns per posting added up.
    """
    # The space inside a multi-word phrase is any run of whitespace:
    # postings wrap lines mid-phrase ("Spring\nBoot") and paste with
    # tabs, double spaces, or non-breaking spaces, and the literal
    # single space missed every one of those.
    body = re.escape(phrase).replace(r"\ ", r"\s+")
    return re.compile(
        rf"(?<!{_TOKEN_CHAR}){body}(?![a-z0-9+#/-]|\.+{_TOKEN_CHAR})"
    )


def _phrase_in_text(phrase: str, lowered: str) -> bool:
    """True when the phrase appears in lowered text as a standalone phrase."""
    return _phrase_pattern(phrase).search(lowered) is not None


# A component word that only appears inside a longer skill name is not a
# separate requirement: "React Native" is not a posting asking for React
# (web), the "JS" in "Next JS" is part of the framework name rather than
# a standalone JavaScript mention, and "Apache Spark" is not asking for
# bare "Apache". Each entry maps the component skill to the longer skill
# names that absorb it; the component only counts when it also appears
# outside those names. ("Spring Boot" is deliberately not here: Boot
# postings do want Spring. "GitHub Actions" likewise still counts as
# GitHub — Actions is a feature of GitHub, not a separate tool.)
_COMPONENT_ABSORBED_BY = {
    "react": ("react native", "react-native", "reactnative"),
    "javascript": ("next js", "node js", "vue js", "react js", "angular js",
                   "nest js", "express js"),
    "apache": ("apache spark", "apache kafka", "apache airflow",
               "apache hadoop"),
    # The "java" in "Java Script" names JavaScript, not Java: a
    # posting asking for the split spelling is not asking for both.
    "java": ("java script",),
    # Same shape: the "git" in "Git Hub" names GitHub, not Git,
    # and the "CI" in "Circle CI" names CircleCI, not generic
    # CI/CD practice.
    "git": ("git hub", "git lab"),
    "ci/cd": ("circle ci",),
    # The "sql" in "Postgre SQL" / "My SQL" names the database,
    # not a separate generic-SQL requirement.
    "sql": ("postgre sql", "my sql", "sql lite"),
}


def _absorbed_spans(lowered: str, phrases) -> list:
    """Spans of the longer skill names in lowered text."""
    spans = []
    for phrase in phrases:
        spans.extend(m.span() for m in _phrase_pattern(phrase).finditer(lowered))
    return spans


def _covered(span, spans) -> bool:
    """True when span sits entirely inside one of the given spans."""
    return any(start <= span[0] and span[1] <= end for start, end in spans)


def _has_standalone_occurrence(lowered: str, skill: str, spans) -> bool:
    """True when some surface form of skill occurs outside the spans.

    Every spelling that resolves to the skill counts ("js" as well as
    "javascript"), so a posting that says "JavaScript and Next JS"
    still credits JavaScript — only the "JS" inside "Next JS" is
    absorbed. A form joined to another word ("react" in "react/node")
    counts too: the join names two skills, not a longer name — only an
    occurrence inside one of the spans is absorbed. Parts ride on their
    token's span, so "react" inside "react-native" is still covered by
    the "react native" span.
    """
    forms = [f for f in SKILL_TOKENS | set(SKILL_ALIASES)
             if canonicalize(f) == skill]
    # A multi-word form ("java script" for javascript) never shows
    # up as a single token below, so check its phrase occurrences
    # directly: one outside the absorbed spans is standalone.
    for form in forms:
        if " " in form or "/" in form or "." in form:
            if any(not _covered(m.span(), spans)
                   for m in _phrase_pattern(form).finditer(lowered)):
                return True
    for match in re.finditer(r"[a-z0-9][a-z0-9+#./\-]*", lowered):
        token = match.group(0).rstrip(".")
        # The span ends where the token does, not where its
        # sentence-final dots do: "Circle CI." otherwise left the
        # "ci" token poking past the "circle ci" span, so it read
        # as a standalone CI mention.
        span = (match.start(), match.start() + len(token))
        for part in [token, *_split_compound(token)]:
            # A yearly edition is a javascript surface form too, even
            # though the pattern spellings are not listed in forms:
            # without this, "ES2025" alone was absorbed by the
            # "next js" rule below and dropped from the extraction.
            if (part in forms or _version_base(part) in forms
                    or (skill == "javascript"
                        and _is_es_year_spelling(part))) \
                    and not _covered(span, spans):
                return True
    return False


def extract_required_skills(posting: str) -> List[str]:
    """Find recognizable skill tokens inside a job posting.

    Multi-word tokens (e.g. "spring boot") match against the raw text,
    single-word tokens match against tokenized words. Aliases (e.g. "k8s")
    are resolved to their canonical form ("kubernetes"). Hyphenated
    spellings such as "REST-API" or "machine-learning" are matched through
    aliases, since the tokenizer keeps hyphens inside tokens. Bare "go"
    and "rest" need a tech-ish spelling ("Go"/"REST") — plain lowercase
    English words don't count (issue #6).
    """
    if not isinstance(posting, str):
        # Same boundary rule as canonicalize: a None or bytes posting used
        # to crash on .lower() with a bare AttributeError.
        raise TypeError(f"posting must be a string, got {type(posting).__name__}")
    lowered = posting.lower()
    # Strip sentence-final dots: "TS." must tokenize as "ts", not "ts.".
    tokens = {t.rstrip(".") for t in tokenize(posting)}
    # A skill joined to another word ("Python/Java", "Python-based") is
    # one token, so the bare skill never matched: the parts name skills
    # too ("python/java" also means python and java).
    tokens |= {part for t in tokens for part in _split_compound(t)}
    # Version-suffixed spellings ("Python3", "C++17") name the same skill
    # as the bare token, so they match too.
    tokens |= {base for t in tokens if (base := _version_base(t)) is not None}
    # A yearly edition ("ES2025") is javascript by pattern, not by
    # alias, so the scan below would never see it: expand it here
    # the same way version suffixes expand above.
    if any(_is_es_year_spelling(t) for t in tokens):
        tokens.add("javascript")
    # Hyphens and underscores join the words of a multi-word skill
    # ("spring-boot", "machine_learning") the same way: phrase
    # matching reads both as spaces, so those spellings match
    # "spring boot" and "machine learning". The swap is
    # length-preserving, so the absorbed-component spans below still
    # line up with the original text.
    phrase_text = lowered.replace("-", " ").replace("_", " ")
    found = []
    # Scan both canonical tokens and known aliases; aliases resolve to
    # their canonical form below.
    for skill in sorted(SKILL_TOKENS | set(SKILL_ALIASES)):
        if " " in skill or "/" in skill or "." in skill:
            if _phrase_in_text(skill, phrase_text):
                found.append(skill)
        elif skill in tokens:
            pattern = _CASE_SENSITIVE_SKILLS.get(skill)
            if pattern is not None and not pattern.search(posting):
                # Ordinary English word, not a tech skill (issue #6).
                continue
            found.append(skill)
    # Resolve aliases and de-duplicate, keeping sorted order.
    found = sorted({canonicalize(s) for s in found})
    # A component skill only ever seen inside a longer skill name is not
    # a separate requirement (see _COMPONENT_ABSORBED_BY): drop it
    # unless it also appears on its own elsewhere in the posting.
    for component, absorbing in _COMPONENT_ABSORBED_BY.items():
        if component in found and not _has_standalone_occurrence(
            phrase_text, component, _absorbed_spans(phrase_text, absorbing)
        ):
            found.remove(component)
    return found


def skill_mentions(posting: str, required: List[str]) -> Dict[str, int]:
    """Count how often each required skill appears in a posting.

    Alias spellings (e.g. "k8s") count toward their canonical skill
    ("kubernetes"), matching the behavior of extract_required_skills.
    A non-string posting raises TypeError, like extract_required_skills.
    Single-word skills count whole-token occurrences and multi-word
    skills (e.g. "spring boot") count substring occurrences — the same
    rules extract_required_skills uses, so the counts always agree with
    what the extractor found. Skills never mentioned map to 0. Bare "go"
    and "rest" only count in their tech spellings ("Go"/"GO", "REST"):
    a lowercase "go" in "we go the extra mile" is plain English, not a
    mention of the language (issue #28). One occurrence counts once
    even when several surface forms of the skill match it
    ("docker-compose" is one mention of "docker compose", not two).
    """
    if not isinstance(posting, str):
        raise TypeError(f"posting must be a string, got {type(posting).__name__}")
    if isinstance(required, str):
        # Same bare-string rule as match(): a bare "python" is one
        # skill, not six one-letter ones.
        required = [required]
    lowered = posting.lower()
    # Raw token list (not the deduped set from tokenize): duplicates matter
    # for counting. Spans ride along so a component skill (see
    # _COMPONENT_ABSORBED_BY) only counts occurrences outside the longer
    # skill names that absorb it. One finditer pass over the original
    # posting yields both the lowered tokens and the case-preserving
    # tokens the gated "go"/"rest" check needs below: the old code ran a
    # second findall over the original text for the raw tokens, and a
    # casefold-expanding character (e.g. "İ" → "i̇") makes the lowered
    # text longer, so the two lists could disagree in length and zip()
    # paired raw tokens with the wrong spans.
    raw_hits = [
        # Span ends at the token, not its sentence-final dots, so
        # an absorbed component at sentence end ("Circle CI.")
        # stays inside the longer name's span.
        (t := m.group(0).rstrip("."), (m.start(), m.start() + len(t)))
        for m in re.finditer(r"[a-zA-Z0-9][a-zA-Z0-9+#./\-]*", posting)
    ]
    token_hits = [(t.lower(), span) for t, span in raw_hits]
    tokens = [t for t, _ in token_hits]
    token_spans = [span for _, span in token_hits]
    # Same compound-token rule as extract_required_skills: the parts of
    # a joined token ("python/java", "python-based") count as mentions
    # too, riding on the token's span so the absorbed-component rule
    # below still applies to them.
    for t, span in token_hits:
        for part in _split_compound(t):
            tokens.append(part)
            token_spans.append(span)
    # Hyphens and underscores join the words of a multi-word skill
    # ("spring-boot", "machine_learning"): phrase counting reads
    # both as spaces, like the extractor does.
    phrase_text = lowered.replace("-", " ").replace("_", " ")
    # Same version-suffix rule as extract_required_skills, so the counts
    # always agree with what the extractor found. A version-derived base
    # rides on its token's span ("python3" is one mention of python,
    # not a second one): the count below merges it with any other form
    # matching the same text instead of counting the mention twice.
    versioned = [(base, span) for t, span in zip(tokens, token_spans)
                 if (base := _version_base(t)) is not None]
    tokens += [base for base, _ in versioned]
    token_spans += [span for _, span in versioned]
    # Case-preserving tokens, for the gated skills above: the lowered
    # tokens can't tell "Go" the language from "go" the English word.
    # They come from the same finditer pass as the spans, so the two
    # lists always line up.
    raw_tokens = [t for t, _ in raw_hits]
    # All surface forms that resolve to each canonical skill.
    forms: Dict[str, List[str]] = {}
    for form in sorted(SKILL_TOKENS | set(SKILL_ALIASES)):
        forms.setdefault(canonicalize(form), []).append(form)
    mentions = {}
    for skill in required:
        # match_key, not canonicalize: a versioned requirement
        # ("python3") counts bare mentions too, the way match()
        # treats it as the same skill.
        canon = match_key(skill)
        # Occurrence spans (start, end) in the lowered posting, one per
        # mention. A single mention can match several surface forms of
        # the same skill — "docker-compose" is both the token
        # "docker-compose" and the phrase "docker compose", "Apache
        # Spark" is both the token "spark" and the phrase "apache
        # spark", "REST API" is both the gated token "REST" and the
        # phrase "rest api" — so spans are collected first and merged
        # before counting: overlapping spans are one mention, not two.
        # The old code summed one count per form, so a posting that
        # said "docker-compose" once reported "mentioned 2x" and
        # inflated the rank tie-breaker the same way.
        spans: list = []
        for form in forms.get(canon, [canon]):
            pattern = _CASE_SENSITIVE_SKILLS.get(form)
            if pattern is not None:
                # Gated skill: only tokens spelled like the tech term
                # count ("Go"/"GO", "REST"). A compound token ("Go/Java")
                # counts once through the part that matches; a token
                # that is itself another surface form of the same skill
                # ("REST-API") is left to that form's own count below,
                # so one occurrence never counts twice. The part rides
                # on its token's span, like the compound parts above.
                for (_, span), t in zip(token_hits, raw_tokens):
                    if t.lower() in forms.get(canon, []) and t.lower() != form:
                        continue
                    if any(p.lower() == form and pattern.search(p)
                           for p in _split_compound(t) or [t]):
                        spans.append(span)
            elif " " in form or "/" in form or "." in form:
                spans.extend(
                    m.span() for m in _phrase_pattern(form).finditer(phrase_text)
                )
            elif canon in _COMPONENT_ABSORBED_BY:
                # Same rule as extract_required_skills: a token inside a
                # longer skill name ("react" in "React Native") is not a
                # mention of the component skill on its own.
                absorbed = _absorbed_spans(phrase_text, _COMPONENT_ABSORBED_BY[canon])
                spans.extend(
                    span for t, span in zip(tokens, token_spans)
                    if t == form
                    and (span is None or not _covered(span, absorbed))
                )
            else:
                spans.extend(
                    span for t, span in zip(tokens, token_spans)
                    if t == form
                )
        if canon == "javascript":
            # Yearly editions resolve by pattern, so they are not in
            # the surface forms above: count their tokens here, on
            # their own spans, so "ES2025" is one mention the way
            # extract_required_skills finds it.
            spans.extend(
                span for t, span in zip(tokens, token_spans)
                if _is_es_year_spelling(t)
            )
        # Merge overlapping spans, then count what remains.
        located = sorted(s for s in spans if s is not None)
        total = len(spans) - len(located)
        end = -1
        for start, stop in located:
            if start >= end:
                total += 1
                end = stop
            elif stop > end:
                end = stop
        mentions[skill] = total
    return mentions


def match(profile_skills: List[str], required: List[str]) -> Dict[str, object]:
    """Compare profile skills against required skills.

    Returns matched and missing skills plus a 0-100 fit score. Skill
    aliases (see SKILL_ALIASES) resolve on both sides, so a profile with
    "kubernetes" matches a posting asking for "k8s".

    When the posting has no recognizable requirements, the score is None
    (and no_requirements is True) instead of 0 — a bare 0/100 is
    indistinguishable from a true 0% fit (issue #10).
    """
    if isinstance(profile_skills, str):
        # A bare "python" where a list belongs used to iterate character
        # by character, so match("python", ["python"]) scored 0/100 and
        # match(["python"], "python") reported p/y/t/h/o/n as required
        # skills. The profile loader wraps bare strings the same way;
        # do it here too.
        profile_skills = [profile_skills]
    if isinstance(required, str):
        required = [required]
    have = {canonicalize(s) for s in profile_skills}
    # A versioned profile skill ("python3", "c++17") names the same skill
    # as the bare posting spelling (issue #68): the posting side already
    # expands version suffixes in extract_required_skills, but the profile
    # side never did, so match(["python3"], ["python"]) scored 0/100.
    have |= {base for s in profile_skills
             if (base := _version_base(canonicalize(s))) is not None}
    # match_key, not canonicalize: a versioned requirement ("python3")
    # is the bare skill, the same expansion the profile side gets
    # above — otherwise match(["python"], ["python3"]) scored 0.
    # Blank entries are not requirements (issue #96): a "" in the list
    # used to count as a skill nothing could match, so an all-blank
    # list scored 0 instead of reporting no requirements.
    req = list(dict.fromkeys(
        key for s in required if (key := match_key(s))
    ))  # de-duplicate, keep order
    matched = [s for s in req if s in have]
    missing = [s for s in req if s not in have]
    no_requirements = not req
    score = None if no_requirements else round(100 * len(matched) / len(req))
    return {
        "score": score,
        "no_requirements": no_requirements,
        "matched": matched,
        "missing": missing,
        "required": req,
    }


def rank_postings(
    profile_skills: List[str], postings: List[Tuple[str, str]]
) -> List[Dict[str, object]]:
    """Rank (label, posting_text) pairs by match score, best first.

    Postings tied on score are ordered by mention depth: the total number
    of times the matched skills appear in the posting. A posting that says
    "Python" five times is more about Python than one that says it once,
    so it ranks first among equals. The report dicts themselves are
    unchanged — only the order differs.
    Postings with no recognizable skills (score None) sort last, below
    even a true 0/100 (issue #10).
    """
    scored = []
    for label, text in postings:
        report = match(profile_skills, extract_required_skills(text))
        report["label"] = label
        mentions = skill_mentions(text, report["required"])
        depth = sum(mentions.get(s, 0) for s in report["matched"])
        # analyze --json already includes mentions; rank --json used to
        # drop them even though they were computed here for tie-breaking.
        report["mentions"] = mentions
        # The depth itself is the tie-breaker: keep it on the report so
        # callers (rank's text rows, --json) can show why equal scores
        # ordered the way they did instead of looking arbitrary.
        report["depth"] = depth
        scored.append((report, depth))
    scored.sort(
        key=lambda pair: (
            pair[0]["score"] is not None,
            pair[0]["score"] if pair[0]["score"] is not None else -1,
            pair[1],
        ),
        reverse=True,
    )
    return [report for report, _ in scored]
