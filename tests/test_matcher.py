from applymap import matcher


def test_extract_required_skills_finds_tokens():
    posting = "We need a Python developer with React, Docker and SQL experience."
    found = matcher.extract_required_skills(posting)
    assert "python" in found
    assert "react" in found
    assert "docker" in found
    assert "sql" in found


def test_extract_required_skills_multiword():
    posting = "Experience with spring boot and machine learning preferred."
    found = matcher.extract_required_skills(posting)
    assert "spring boot" in found
    assert "machine learning" in found


def test_extract_required_skills_empty_posting():
    assert matcher.extract_required_skills("") == []


def test_match_scores_overlap():
    report = matcher.match(["python", "sql"], ["python", "sql", "react"])
    assert report["score"] == 67  # 2 of 3
    assert report["matched"] == ["python", "sql"]
    assert report["missing"] == ["react"]


def test_match_no_requirements_scores_none():
    # A posting with no recognizable skills is not a 0% fit (issue #10):
    # the score is None and the flag says so explicitly.
    report = matcher.match(["python"], [])
    assert report["score"] is None
    assert report["no_requirements"] is True
    assert report["matched"] == []
    assert report["missing"] == []


def test_match_dedupes_required():
    report = matcher.match(["python"], ["python", "python", "react"])
    assert report["required"] == ["python", "react"]


def test_rank_postings_orders_best_first():
    postings = [
        ("bad-fit", "We need Kubernetes and Rust and Go engineers."),
        ("good-fit", "Python developer with SQL experience."),
    ]
    ranked = matcher.rank_postings(["python", "sql"], postings)
    assert ranked[0]["label"] == "good-fit"
    assert ranked[1]["label"] == "bad-fit"
    assert ranked[0]["score"] > ranked[1]["score"]


def test_extract_resolves_aliases():
    found = matcher.extract_required_skills("We run k8s in production with a TS frontend.")
    assert "kubernetes" in found
    assert "typescript" in found
    assert "k8s" not in found
    assert "ts" not in found


def test_extract_alias_dedupes():
    found = matcher.extract_required_skills("Postgres and PostgreSQL required.")
    assert found == ["postgresql"]


def test_match_resolves_aliases_on_both_sides():
    report = matcher.match(["kubernetes", "javascript"], ["k8s", "js", "go"])
    assert report["score"] == 67  # 2 of 3
    assert report["matched"] == ["kubernetes", "javascript"]
    assert report["missing"] == ["go"]


def test_extract_finds_newer_stack_tokens():
    posting = (
        "We need Kafka and Elasticsearch experience. "
        "S3 and Lambda a plus; Vite or Express on the frontend."
    )
    found = matcher.extract_required_skills(posting)
    for skill in ("kafka", "elasticsearch", "s3", "lambda", "vite", "express"):
        assert skill in found


def test_extract_golang_alias_resolves_to_go():
    assert matcher.canonicalize("golang") == "go"
    found = matcher.extract_required_skills("Golang backend developer")
    assert "go" in found
    assert "golang" not in found


def test_extract_dotted_and_fused_framework_spellings():
    # "Express.js" and "TailwindCSS" are single tokens to the tokenizer,
    # so the bare "express"/"tailwind" tokens never matched them before.
    found = matcher.extract_required_skills(
        "Express.js API with TailwindCSS styling, tailwind-css a plus."
    )
    assert "express" in found
    assert "tailwind" in found
    assert "express.js" not in found
    assert "tailwindcss" not in found
    assert "tailwind-css" not in found


def test_canonicalize_unknown_passes_through():
    assert matcher.canonicalize("  Python ") == "python"
    assert matcher.canonicalize("cobol") == "cobol"


def test_extract_ignores_sentence_final_dots():
    found = matcher.extract_required_skills("We need Python, SQL and Docker.")
    assert "python" in found
    assert "sql" in found
    assert "docker" in found


def test_tokenize_keeps_tech_tokens_and_lowercases():
    tokens = matcher.tokenize("Python, Node.js and C++ devs wanted.")
    assert "python" in tokens
    assert "node.js" in tokens
    assert "c++" in tokens
    assert "Python" not in tokens


def test_extract_required_skills_finds_hyphenated_tokens():
    posting = (
        "REST-API design, CI-CD pipelines, Open-API specs, "
        "and React-Native apps."
    )
    found = matcher.extract_required_skills(posting)
    assert "rest" in found
    assert "rest-api" not in found
    assert "ci/cd" in found
    assert "openapi" in found
    assert "react-native" in found


def test_extract_hyphenated_spellings_match_profile_skills():
    posting = "Node-JS and Next-JS experience; a machine-learning background is a plus."
    found = matcher.extract_required_skills(posting)
    assert "node" in found
    assert "nextjs" in found
    assert "machine learning" in found
    report = matcher.match(["node", "javascript"], found)
    assert "node" in report["matched"]


def test_skill_mentions_counts_repeated_and_alias_forms():
    posting = (
        "Kubernetes engineer. We run Kubernetes at scale and our k8s "
        "clusters need a Kubernetes-minded SRE."
    )
    mentions = matcher.skill_mentions(posting, ["kubernetes", "python"])
    # 2x whole-token "kubernetes" + 1x "k8s" + 1x "Kubernetes-minded":
    # the hyphenated mention names the skill too, like the extractor.
    assert mentions["kubernetes"] == 4
    assert mentions["python"] == 0


def test_skill_mentions_multiword_counts_substrings():
    posting = "Machine learning team; machine learning is our core product."
    mentions = matcher.skill_mentions(posting, ["machine learning"])
    assert mentions["machine learning"] == 2


def test_skill_mentions_uses_same_rules_as_extractor():
    # "go" reaches the extractor here through the "golang" alias, not
    # through the plain English word — mentions must agree (issue #28):
    # only the alias occurrence counts, the English "go" does not.
    posting = "We go the extra mile for our customers. Golang a plus."
    assert "go" in matcher.extract_required_skills(posting)
    mentions = matcher.skill_mentions(posting, ["go"])
    assert mentions["go"] == 1  # the "golang" alias only


def test_skill_mentions_ignores_plain_english_go_and_rest():
    posting = (
        "Go developer wanted. We go the extra mile, go team go. "
        "REST API design; get some rest after work."
    )
    mentions = matcher.skill_mentions(posting, ["go", "rest"])
    assert mentions["go"] == 1  # only the "Go" token, not the English words
    assert mentions["rest"] == 1  # only "REST", not lowercase "rest"


def test_extract_resolves_fused_js_spellings():
    found = matcher.extract_required_skills(
        "We need a NodeJS developer with ReactJS and VueJS experience."
    )
    assert "node" in found
    assert "react" in found
    assert "vue" in found
    assert "nodejs" not in found
    assert "reactjs" not in found
    assert "vuejs" not in found


def test_skill_mentions_counts_fused_spellings():
    posting = "NodeJS role: NodeJS and Node.js experience with NodeJS stack."
    mentions = matcher.skill_mentions(posting, ["node"])
    assert mentions["node"] == 4  # nodejs x3 + node.js x1


def test_rank_tiebreak_favors_deeper_skill_mentions():
    # Both postings score 100; the one mentioning python more often wins.
    skills = ["python"]
    shallow = "We need python."
    deep = "Python python python! Python everywhere."
    ranked = matcher.rank_postings(skills, [("shallow", shallow), ("deep", deep)])
    assert [r["label"] for r in ranked] == ["deep", "shallow"]
    assert all(r["score"] == 100 for r in ranked)


def test_rank_higher_score_still_beats_mention_depth():
    skills = ["python", "sql"]
    fit = "We need python and sql."  # score 100
    deep_miss = "Kubernetes kubernetes kubernetes! We also want golang."  # score 0
    ranked = matcher.rank_postings(skills, [("deep", deep_miss), ("fit", fit)])
    assert [r["label"] for r in ranked] == ["fit", "deep"]


def test_rank_tiebreak_keeps_report_schema_unchanged():
    # The tie-break must not add new keys to the report dicts beyond
    # mentions and depth, which rank reports now carry like analyze
    # reports do — depth is what the tie-break sorts on, so it belongs
    # on the report for callers to show.
    ranked = matcher.rank_postings(["python"], [("a", "python"), ("b", "python python")])
    assert set(ranked[0]) == {"score", "no_requirements", "matched",
                             "missing", "required", "label", "mentions",
                             "depth"}
    assert ranked[0]["depth"] == 2  # "python python"
    assert ranked[1]["depth"] == 1


def test_extract_finds_devops_stack_tokens():
    posting = (
        "DevOps engineer: microservices on Kubernetes, websockets APIs, "
        "serverless on AWS. Maven or Gradle builds; Helm charts; "
        "PowerShell and Unix scripting."
    )
    found = matcher.extract_required_skills(posting)
    for skill in (
        "devops", "microservices", "websockets", "serverless",
        "maven", "gradle", "helm", "powershell", "unix",
    ):
        assert skill in found


def test_extract_resolves_restful_and_singular_forms():
    found = matcher.extract_required_skills(
        "RESTful APIs and a microservice architecture."
    )
    assert "rest" in found
    assert "restful" not in found
    assert "microservices" in found
    assert "microservice" not in found


def test_multiword_skills_need_word_boundaries():
    # "spring bootcamp" is not "spring boot" (issue #13); the plain
    # "spring" token still matches as before.
    found = matcher.extract_required_skills(
        "Join our spring bootcamp program to learn Python."
    )
    assert "spring boot" not in found
    assert "spring" in found
    assert "python" in found


def test_multiword_skill_still_matches_standalone():
    found = matcher.extract_required_skills("We need Spring Boot and python.")
    assert "spring boot" in found


def test_phrase_skill_matches_at_sentence_end():
    # Issue #43: the trailing dot used to block the phrase match.
    found = matcher.extract_required_skills("Experience with spring boot.")
    assert "spring boot" in found
    found = matcher.extract_required_skills("We use React.js.")
    assert "react" in found
    # A dot followed by more token characters is not sentence end.
    found = matcher.extract_required_skills("See spring boot.js docs.")
    assert "spring boot" not in found


def test_skill_mentions_counts_standalone_phrases_only():
    mentions = matcher.skill_mentions(
        "spring bootcamp spring boot spring boot", ["spring boot"]
    )
    assert mentions["spring boot"] == 2


def test_extract_ignores_plain_english_go_and_rest():
    # The words "go"/"rest" in ordinary prose are not skills (issue #6).
    found = matcher.extract_required_skills(
        "We offer a great place to go further and get plenty of rest."
    )
    assert "go" not in found
    assert "rest" not in found


def test_extract_keeps_tech_spellings_of_go_and_rest():
    found = matcher.extract_required_skills(
        "Experience with Go and REST APIs required."
    )
    assert "go" in found
    assert "rest" in found


def test_extract_all_caps_go_counts_as_the_language():
    # Postings often shout the language: "GO developer" is the language,
    # not the English verb (issue #6's gate only allowed "Go" before).
    found = matcher.extract_required_skills(
        "GO developer wanted: goroutines, channels, and strong testing habits."
    )
    assert "go" in found


def test_extract_unambiguous_alias_forms_still_match():
    # golang/restful/rest-api are unambiguous: they don't need the
    # capitalized spelling to count (issue #6).
    found = matcher.extract_required_skills(
        "golang developer; RESTful service design; rest-api experience."
    )
    assert "go" in found
    assert "rest" in found


def test_rank_sorts_no_requirements_postings_last():
    # A posting with no recognizable skills (score None) ranks below even
    # a true 0/100 (issue #10).
    ranked = matcher.rank_postings(
        ["python"],
        [
            ("skill-less", "A great place to work with motivated people."),
            ("zero-fit", "Kubernetes and Rust engineers wanted."),
        ],
    )
    assert [r["label"] for r in ranked] == ["zero-fit", "skill-less"]
    assert ranked[0]["score"] == 0
    assert ranked[1]["score"] is None


def test_match_sets_no_requirements_false_when_skills_exist():
    report = matcher.match(["python"], ["python", "react"])
    assert report["no_requirements"] is False
    assert report["score"] == 50


def test_extract_finds_infra_and_testing_tokens():
    found = matcher.extract_required_skills(
        "Ansible playbooks, nginx reverse proxy, Prometheus and Grafana "
        "dashboards, Cypress end-to-end tests."
    )
    assert {"ansible", "nginx", "prometheus", "grafana", "cypress"} <= set(found)


def test_rank_includes_mention_counts():
    ranked = matcher.rank_postings(["python"], [("a", "python python")])
    assert ranked[0]["mentions"] == {"python": 2}


def test_non_string_posting_raises_type_error():
    import pytest

    with pytest.raises(TypeError, match="posting must be a string"):
        matcher.extract_required_skills(None)
    with pytest.raises(TypeError, match="posting must be a string"):
        matcher.skill_mentions(123, ["python"])
    with pytest.raises(TypeError, match="skill must be a string"):
        matcher.canonicalize(["python"])


def test_extract_docker_compose():
    found = matcher.extract_required_skills(
        "Experience with docker compose for local development.")
    assert "docker compose" in found
    found = matcher.extract_required_skills(
        "We run everything with docker-compose.")
    assert "docker compose" in found


def test_extract_dotted_framework_spellings():
    found = matcher.extract_required_skills(
        "Frontend role: React.js and Vue.js experience required.")
    assert "react" in found
    assert "vue" in found
    found = matcher.extract_required_skills(
        "Angular.js maintenance work on a legacy app.")
    assert "angular" in found


def test_extract_space_spellings_match_profile_skills():
    # "React Native" and "Next JS" are the common spellings in real
    # postings; they used to resolve to "react" / nothing, so a profile
    # listing "react-native" missed those postings entirely.
    found = matcher.extract_required_skills(
        "We need React Native experience and a Next JS developer.")
    assert "react-native" in found
    assert "nextjs" in found
    report = matcher.match(["react-native", "nextjs"], found)
    assert report["matched"] == ["nextjs", "react-native"]


def test_skill_mentions_counts_space_spellings():
    posting = "React Native and React Native again, plus Next JS work."
    mentions = matcher.skill_mentions(posting, ["react-native", "nextjs"])
    assert mentions["react-native"] == 2
    assert mentions["nextjs"] == 1


def test_extract_finds_data_stack_tokens():
    # Data-engineering and analytics postings name Spark, Snowflake,
    # Databricks, Tableau, Looker, SageMaker, and Power BI constantly;
    # none of them were in the vocabulary, so those postings scored on
    # the few generic skills they happened to mention.
    found = matcher.extract_required_skills(
        "Data engineer: Spark, Snowflake, Databricks, Tableau, Looker, "
        "SageMaker, and Power BI experience required.")
    assert found == ["databricks", "looker", "power bi", "sagemaker",
                     "snowflake", "spark", "tableau"]


def test_extract_data_stack_alias_spellings():
    found = matcher.extract_required_skills(
        "Apache Spark pipelines and PowerBI dashboards.")
    assert "spark" in found
    assert "power bi" in found
    report = matcher.match(["spark", "power bi"], found)
    assert report["matched"] == ["power bi", "spark"]


def test_extract_finds_backend_and_data_tokens():
    # Backend and data postings name gRPC, Celery, BigQuery, Redshift,
    # and Jupyter constantly; none were in the vocabulary, so those
    # postings scored on the few generic skills they happened to mention.
    found = matcher.extract_required_skills(
        "Backend engineer: gRPC services, Celery workers, BigQuery, "
        "Redshift, and Jupyter notebooks.")
    assert found == ["bigquery", "celery", "grpc", "jupyter", "redshift"]


def test_extract_backend_alias_spellings():
    # Fused spellings ("SpringBoot", "ReactNative") and versioned ones
    # ("OAuth2") are single tokens in a posting, so the bare skill
    # never matched them.
    found = matcher.extract_required_skills(
        "SpringBoot microservices, ReactNative app, OAuth2 login.")
    assert "spring boot" in found
    assert "react-native" in found
    assert "oauth" in found
    report = matcher.match(["spring boot", "react-native", "oauth"], found)
    assert report["matched"] == ["oauth", "react-native", "spring boot"]


def test_extract_finds_api_aws_data_and_framework_tokens():
    # API tooling, AWS services, data tools, and frameworks that show
    # up constantly in postings but were missing from the vocabulary,
    # so those postings scored on the few generic skills they happened
    # to mention.
    found = matcher.extract_required_skills(
        "Backend engineer: Postman, EKS, ECS, RDS, SQS, SNS, "
        "CloudFormation, CloudWatch, Flink, Hive, Presto, Trino, "
        "ClickHouse, DuckDB, Polars, Storybook, Webpack, ESLint, "
        "Hibernate, JPA, Micronaut, Quarkus, Deno, Bun, ArgoCD, Istio, "
        "Consul, Vault, Splunk, New Relic, SAML, LDAP, SSO.")
    assert found == [
        "argocd", "bun", "clickhouse", "cloudformation", "cloudwatch",
        "consul", "deno", "duckdb", "ecs", "eks", "eslint", "flink",
        "hibernate", "hive", "istio", "jpa", "ldap", "micronaut",
        "new relic", "polars", "postman", "presto", "quarkus", "rds",
        "saml", "sns", "splunk", "sqs", "sso", "storybook", "trino",
        "vault", "webpack",
    ]


def test_extract_swagger_argo_cd_and_cloud_formation_aliases():
    # "Swagger" is the tooling for OpenAPI, "Argo CD" is two words,
    # and "Cloud Formation" is two words; each must resolve to the
    # same skill as the bare token, on both sides of a match.
    found = matcher.extract_required_skills(
        "Swagger docs, Argo-CD deploys, Cloud Formation templates.")
    assert "openapi" in found
    assert "argocd" in found
    assert "cloudformation" in found
    report = matcher.match(
        ["swagger", "argo cd", "cloud formation"], found)
    assert report["matched"] == ["argocd", "cloudformation", "openapi"]


def test_extract_finds_platform_and_tool_tokens():
    # Languages, platforms and tools that show up constantly in postings
    # but were missing from the vocabulary, so those postings scored on
    # the few generic skills they happened to mention.
    found = matcher.extract_required_skills(
        "Scala, Perl, Lua, Elixir, Erlang, Clojure, Haskell, Solidity, "
        "Matlab, GitLab, Bitbucket, CircleCI, Confluence, Slack, Excel, "
        "Redux, Sass, Bootstrap, Hadoop, Cassandra, Neo4j, Firestore, "
        "SQLAlchemy, LangChain, HuggingFace, OpenCV, MLflow, Apache, "
        "Windows, Android, iOS, WordPress, Shopify, Unity, Puppet, "
        "Datadog, Sentry.")
    assert found == [
        "android", "apache", "bitbucket", "bootstrap", "cassandra",
        "circleci", "clojure", "confluence", "datadog", "elixir",
        "erlang", "excel", "firestore", "gitlab", "hadoop", "haskell",
        "huggingface", "ios", "langchain", "lua", "matlab", "mlflow",
        "neo4j", "opencv", "perl", "puppet", "redux", "sass", "scala",
        "sentry", "shopify", "slack", "solidity", "sqlalchemy", "unity",
        "windows", "wordpress",
    ]


def test_extract_hugging_face_alias():
    # "Hugging Face" in a posting is two words; the token is one.
    found = matcher.extract_required_skills(
        "Experience with Hugging Face transformers preferred.")
    assert "huggingface" in found


def test_extract_finds_dotnet_and_data_format_tokens():
    # ".NET" postings only ever matched the C#: the stack itself, the
    # data formats, and the practices postings name constantly were all
    # missing from the vocabulary, so those postings scored on the few
    # generic skills they happened to mention.
    found = matcher.extract_required_skills(
        "C# and .NET developer: JSON and XML APIs, YAML configs, SOAP "
        "services, TDD, CI pipelines, MSSQL Server, macOS experience.")
    assert found == [
        ".net", "c#", "ci/cd", "json", "macos", "soap", "sql", "tdd",
        "xml", "yaml",
    ]


def test_extract_dotnet_alias_spellings():
    # "ASP.NET" is one token, "dotnet" is one token, and "Dot Net" is
    # two words — all the same stack as ".NET", on both sides of a match.
    found = matcher.extract_required_skills(
        "ASP.NET Core, dotnet services, Dot Net framework.")
    assert ".net" in found
    report = matcher.match(["asp.net", "dotnet", "dot net"], found)
    assert report["matched"] == [".net"]


def test_extract_dotnet_ignores_domains():
    # "example.net" is a domain, not the .NET stack: the dot before
    # "net" must not sit right after a token character.
    found = matcher.extract_required_skills(
        "Apply at https://example.net/careers for details.")
    assert ".net" not in found


def test_extract_mac_os_alias():
    # "Mac OS" is two words for the same platform as "macOS".
    found = matcher.extract_required_skills("Mac OS and macOS experience.")
    assert "macos" in found


def test_skill_mentions_counts_dotnet_spellings_once_each():
    # "ASP.NET" is one mention of .NET, not two ("asp.net" the phrase
    # and ".net" the token); a second spelling is a second mention.
    assert matcher.skill_mentions("ASP.NET and .NET", [".net"]) == {".net": 2}
    assert matcher.skill_mentions("ASP.NET only", [".net"]) == {".net": 1}


def test_phrase_pattern_is_cached():
    # Ranking a posting reuses the same phrases for every skill check;
    # the compiled pattern must be built once per phrase, not once per use.
    first = matcher._phrase_pattern("spring boot")
    second = matcher._phrase_pattern("spring boot")
    assert first is second
    assert matcher._phrase_pattern("machine learning") is not first


def test_match_versioned_profile_skills_match_bare_posting_skills():
    # Issue #68: the posting side already expanded version suffixes, but
    # the profile side never did, so a profile listing "python3" scored
    # 0/100 against a posting asking for "python".
    report = matcher.match(["python3"], ["python"])
    assert report["score"] == 100
    assert report["matched"] == ["python"]
    assert report["missing"] == []
    report = matcher.match(["c++17", "vue3"], ["c++", "vue"])
    assert report["score"] == 100
    # "s3" stays itself: stripping its digit would invent "s", which is
    # not a skill — same guard as the posting side.
    report = matcher.match(["s3"], ["s3"])
    assert report["score"] == 100
    report = matcher.match(["s3"], ["python"])
    assert report["score"] == 0


def test_extract_finds_version_suffixed_skills():
    posting = "Python3 and C++17 experience; Vue3 and HTML5 a plus."
    found = matcher.extract_required_skills(posting)
    assert "python" in found
    assert "c++" in found
    assert "vue" in found
    assert "html" in found


def test_extract_version_suffix_needs_a_known_skill():
    # "s3" and "ec2" are skills in their own right: stripping their
    # trailing digit must not invent "s" or "ec".
    found = matcher.extract_required_skills("S3 and EC2 on AWS.")
    assert "s3" in found
    assert "ec2" in found
    assert "s" not in found
    assert "ec" not in found


def test_skill_mentions_counts_version_suffixed_skills():
    posting = "Python3 every day. Python3 again."
    mentions = matcher.skill_mentions(posting, ["python"])
    assert mentions["python"] == 2


def test_extract_component_skill_not_credited_from_longer_name():
    # "React Native" is not a posting asking for React (web), the "JS"
    # in "Next JS"/"Node JS" is part of the framework name rather than a
    # standalone JavaScript mention, and "Apache Spark" is not asking
    # for bare "Apache" — each used to leak its component word as a
    # separate required skill, inflating the required list.
    assert matcher.extract_required_skills(
        "React Native developer needed.") == ["react-native"]
    assert matcher.extract_required_skills(
        "Next JS developer.") == ["nextjs"]
    assert matcher.extract_required_skills(
        "Node JS backend role.") == ["node"]
    assert matcher.extract_required_skills(
        "Apache Spark pipelines.") == ["spark"]
    assert matcher.extract_required_skills(
        "Apache Kafka and Apache Airflow.") == ["airflow", "kafka"]


def test_extract_component_skill_kept_when_it_appears_standalone():
    # The component still counts when the posting also names it on its
    # own — only the occurrences inside the longer name are absorbed.
    found = matcher.extract_required_skills(
        "We use React and React Native.")
    assert "react" in found
    assert "react-native" in found
    found = matcher.extract_required_skills(
        "JavaScript and Next JS experience.")
    assert "javascript" in found
    assert "nextjs" in found
    found = matcher.extract_required_skills("Apache, Spark and Kafka.")
    assert "apache" in found
    assert "spark" in found
    assert "kafka" in found


def test_skill_mentions_ignores_component_inside_longer_name():
    # Mention counts have to agree with the extractor: "React Native"
    # twice is two react-native mentions and zero react mentions.
    mentions = matcher.skill_mentions(
        "React Native and React Native again.",
        ["react", "react-native"])
    assert mentions["react"] == 0
    assert mentions["react-native"] == 2
    mentions = matcher.skill_mentions(
        "Next JS role with Node JS work.", ["javascript", "nextjs", "node"])
    assert mentions["javascript"] == 0
    assert mentions["nextjs"] == 1
    assert mentions["node"] == 1


def test_extract_finds_slash_joined_skills():
    # Postings constantly write "Python/Java" or "C/C++": the joined
    # spelling used to be one token, so neither skill matched at all.
    found = matcher.extract_required_skills("Python/Java developer needed.")
    assert "python" in found
    assert "java" in found
    found = matcher.extract_required_skills("Experience with C/C++ and Go.")
    assert "c++" in found
    assert "go" in found
    found = matcher.extract_required_skills("React/Node stack.")
    assert "react" in found
    assert "node" in found
    found = matcher.extract_required_skills("Python/JavaScript/TypeScript role.")
    assert "python" in found
    assert "javascript" in found
    assert "typescript" in found
    # The one slash-joined skill that already worked stays working.
    assert "ci/cd" in matcher.extract_required_skills("We use CI/CD pipelines.")


def test_extract_finds_hyphen_joined_skills():
    # Same shape with hyphens: "Python-based" is a posting asking for
    # Python, and "Spring-Boot" is one asking for Spring Boot.
    found = matcher.extract_required_skills("Python-based tooling.")
    assert "python" in found
    found = matcher.extract_required_skills("Spring-Boot microservices.")
    assert "spring" in found
    assert "spring boot" in found
    found = matcher.extract_required_skills("Power-BI dashboards.")
    assert "power bi" in found
    found = matcher.extract_required_skills("Node.js-based backend.")
    assert "node" in found


def test_extract_compound_tokens_keep_component_rule():
    # Splitting "React-Native" must not credit bare React, and the "JS"
    # in "Node-JS"/"Next-JS" is still part of the framework name.
    assert matcher.extract_required_skills(
        "React-Native developer needed.") == ["react-native"]
    assert matcher.extract_required_skills(
        "Node-JS backend role.") == ["node"]
    assert matcher.extract_required_skills(
        "Next-JS developer.") == ["nextjs"]


def test_skill_mentions_counts_compound_tokens():
    # Counts agree with the extractor: the joined occurrence counts once
    # per skill, and "REST-API" still counts once, not twice.
    mentions = matcher.skill_mentions(
        "Python/Java developer, Python again.", ["python", "java"])
    assert mentions["python"] == 2
    assert mentions["java"] == 1
    mentions = matcher.skill_mentions("Go/Java developer.", ["go"])
    assert mentions["go"] == 1
    mentions = matcher.skill_mentions("REST-API design.", ["rest"])
    assert mentions["rest"] == 1


def test_skill_mentions_counts_one_mention_once_across_forms():
    # One mention can match several surface forms of the same skill:
    # "docker-compose" is both the token "docker-compose" and the
    # phrase "docker compose"; "Apache Spark" is both the token
    # "spark" and the phrase "apache spark". Either way it is one
    # mention, not two — the old code summed one count per form.
    cases = [
        ("We use docker-compose daily.", ["docker compose"], 1),
        ("We use machine-learning every day.", ["machine learning"], 1),
        ("We use deep-learning models.", ["deep learning"], 1),
        ("We use CI-CD pipelines.", ["ci/cd"], 1),
        ("We use scikit-learn daily.", ["scikit-learn"], 1),
        ("We use react-native daily.", ["react-native"], 1),
        ("We use Apache Spark daily.", ["spark"], 1),
        ("We use next-js daily.", ["nextjs"], 1),
        ("We use node-js daily.", ["node"], 1),
        ("We use OAuth2 daily.", ["oauth"], 1),
        ("We use tailwind-css daily.", ["tailwind"], 1),
        ("We use REST API design.", ["rest"], 1),
    ]
    for posting, required, expected in cases:
        mentions = matcher.skill_mentions(posting, required)
        assert mentions[required[0]] == expected, posting
    # ...and two real mentions still count twice.
    mentions = matcher.skill_mentions(
        "docker-compose and Docker Compose.", ["docker compose"])
    assert mentions["docker compose"] == 2
    mentions = matcher.skill_mentions(
        "Apache Spark and Spark again.", ["spark"])
    assert mentions["spark"] == 2


def test_hyphenated_and_space_spellings_match_profile_skills():
    # Postings write these skills hyphenated or spaced ("Spring-Boot",
    # "Node JS"); a profile listing the same spelling used to score 0
    # because only the canonical form resolved on the profile side.
    posting = (
        "We need Spring Boot, Power BI, GitHub Actions, Hugging Face, "
        "Apache Spark, Node JS, React JS, Vue JS, Angular JS, Open API "
        "and REST API experience."
    )
    required = matcher.extract_required_skills(posting)
    for skill in ["spring-boot", "power-bi", "github-actions",
                  "hugging-face", "apache-spark", "node js",
                  "react js", "vue js", "angular js", "open api",
                  "rest api"]:
        report = matcher.match([skill], required)
        assert report["matched"], f"{skill} should match {required}"


def test_match_treats_a_bare_string_as_one_skill():
    # A bare "python" where a list belongs used to iterate character by
    # character, so match("python", ["python"]) scored 0/100 and
    # match(["python"], "python") reported p/y/t/h/o/n as required.
    report = matcher.match("python", ["python"])
    assert report["score"] == 100
    assert report["matched"] == ["python"]
    report = matcher.match(["python"], "python")
    assert report["score"] == 100
    assert report["required"] == ["python"]


def test_skill_mentions_treats_a_bare_string_as_one_skill():
    mentions = matcher.skill_mentions("Python python", "python")
    assert mentions == {"python": 2}


def test_extract_finds_plus_joined_skills():
    # Postings write "Python+Java" the same way they write
    # "Python/Java"; the plus used to keep it one token, so neither
    # skill matched at all.
    found = matcher.extract_required_skills("Python+Java developer needed.")
    assert "python" in found
    assert "java" in found
    found = matcher.extract_required_skills("React+Node stack.")
    assert "react" in found
    assert "node" in found
    # "c++" still matches as itself: splitting it only adds "c".
    assert matcher.extract_required_skills("C++ developer.") == ["c++"]
    assert matcher.extract_required_skills("C++17 experience.") == ["c++"]


def test_skill_mentions_counts_plus_joined_skills():
    mentions = matcher.skill_mentions(
        "Python+Java developer, Python again.", ["python", "java"])
    assert mentions["python"] == 2
    assert mentions["java"] == 1
    mentions = matcher.skill_mentions("C++ and C++ again.", ["c++"])
    assert mentions["c++"] == 2


def test_skill_mentions_counts_go_and_rest_after_casefold_expanding_character():
    # "İ" (U+0130, Turkish dotted capital I) lowercases to two
    # characters ("i̇"), so the lowered text is longer than the original
    # and the old code's separate lowercased/raw token lists disagreed
    # in length: zip() paired "Go" with the "Golang" span, and the merge
    # step then counted "Golang Go" as one mention of go, not two.
    assert matcher.skill_mentions("İ Golang Go", ["go"]) == {"go": 2}
    assert matcher.skill_mentions("İ RESTful REST", ["rest"]) == {"rest": 2}
    # The plain-English words still do not count, even after İ.
    mentions = matcher.skill_mentions("İ we go the extra mile. Go!", ["go"])
    assert mentions["go"] == 1


def test_versioned_required_skill_matches_bare_profile_skill():
    # The profile side already expands version suffixes ("python3" in
    # the profile matches "python" required, issue #68); the required
    # side never did, so this scored 0 and reported python3 missing.
    report = matcher.match(["python", "vue"], ["python3", "vue3"])
    assert report["score"] == 100
    assert report["matched"] == ["python", "vue"]
    assert report["missing"] == []
    # Mentions agree: a versioned requirement counts bare mentions too.
    mentions = matcher.skill_mentions("Python and Python3", ["python3"])
    assert mentions == {"python3": 2}


def test_multiword_skills_survive_wrapped_whitespace():
    # Postings wrap lines mid-phrase and paste with tabs / double
    # spaces / non-breaking spaces: "Spring\nBoot" used to report only
    # "spring", and "machine  learning" reported nothing at all.
    posting = "Spring\nBoot, machine  learning, GitHub\tactions, power\u00a0bi."
    found = matcher.extract_required_skills(posting)
    assert "spring boot" in found
    assert "machine learning" in found
    assert "github actions" in found
    assert "power bi" in found
    mentions = matcher.skill_mentions(posting, ["spring boot", "machine learning"])
    assert mentions == {"spring boot": 1, "machine learning": 1}
    # Same slip on the profile side: extra spaces inside the name.
    assert matcher.match(["spring  boot"], ["spring boot"])["score"] == 100


def test_underscore_spellings_of_multiword_skills_match():
    # "machine_learning" is how the skill shows up in tags and
    # filenames; it used to report nothing (the tokenizer splits on
    # the underscore and no phrase ever saw the two words together).
    posting = "machine_learning, spring_boot, github_actions, power_bi"
    found = matcher.extract_required_skills(posting)
    assert "machine learning" in found
    assert "spring boot" in found
    assert "github actions" in found
    assert "power bi" in found
    mentions = matcher.skill_mentions(posting, ["machine learning", "spring boot"])
    assert mentions == {"machine learning": 1, "spring boot": 1}
    # Profile side too.
    assert matcher.match(["machine_learning"], ["machine learning"])["score"] == 100
    assert matcher.match(["scikit_learn"], ["scikit-learn"])["score"] == 100


def test_long_cloud_names_resolve_to_the_short_skills():
    # Postings spell the clouds out: only "azure" used to be found in
    # this line, so an AWS/GCP profile scored as if the posting asked
    # for neither.
    posting = "Amazon Web Services, Google Cloud Platform, Microsoft Azure"
    assert matcher.extract_required_skills(posting) == ["aws", "azure", "gcp"]
    mentions = matcher.skill_mentions(posting, ["aws", "gcp", "azure"])
    assert mentions == {"aws": 1, "gcp": 1, "azure": 1}
    # Both directions: long name on the profile, short in the posting
    # requirements, and the other way round.
    assert matcher.match(
        ["Amazon Web Services", "Google Cloud"], ["aws", "gcp"]
    )["score"] == 100
    assert matcher.match(
        ["aws", "azure"], ["amazon web services", "microsoft azure"]
    )["score"] == 100


def test_match_ignores_blank_required_skills():
    # A blank entry in the required list is not a skill (issue #96):
    # it used to count as a requirement named "" that nothing could
    # match, so an all-blank list scored 0 instead of reporting no
    # requirements, and one blank next to a real skill halved the score.
    report = matcher.match(["python"], ["", "  "])
    assert report["score"] is None
    assert report["no_requirements"] is True
    assert report["required"] == []
    assert report["missing"] == []
    report = matcher.match(["python"], ["python", ""])
    assert report["score"] == 100
    assert report["required"] == ["python"]


def test_rails_postings_extract_rails():
    # "Ruby on Rails" used to extract only ruby, and a bare "Rails
    # developer" posting extracted nothing at all, so a profile
    # listing rails never matched either spelling.
    posting = "Ruby on Rails developer. Rails experience required."
    found = matcher.extract_required_skills(posting)
    assert "rails" in found
    assert "ruby" in found
    mentions = matcher.skill_mentions(posting, ["rails"])
    assert mentions == {"rails": 2}
    # Both directions: the long name on the profile, the short
    # requirement, and the other way round.
    assert matcher.match(["Ruby on Rails"], ["rails"])["score"] == 100
    assert matcher.match(["rails"], ["ruby on rails"])["score"] == 100


def test_ecmascript_postings_extract_javascript():
    # "ECMAScript 2022" / "ES6 modules" extracted nothing (issue #98),
    # so a javascript profile scored no-requirements on postings that
    # name the language by its spec name, and a profile listing "es6"
    # never matched a javascript requirement.
    found = matcher.extract_required_skills(
        "Strong ECMAScript 2022 and ES6 modules experience."
    )
    assert found == ["javascript"]
    assert matcher.skill_mentions(
        "ECMAScript and ES6", ["javascript"]
    ) == {"javascript": 2}
    assert matcher.match(["es6"], ["javascript"])["score"] == 100
    assert matcher.match(["javascript"], ["ecmascript"])["score"] == 100
    assert matcher.match(["ES2015"], ["javascript"])["score"] == 100


def test_c_sharp_and_asp_net_space_spellings_extract():
    # "C Sharp developer" and "ASP NET Core" extracted nothing
    # (issue #100), so those postings scored as no-requirements and a
    # profile listing "c sharp" / "asp net" scored 0 against the
    # c# / .net spellings, even though "node js" and "rest api"
    # space spellings already resolve.
    found = matcher.extract_required_skills(
        "C Sharp developer building ASP NET Core services."
    )
    assert found == [".net", "c#"]
    # Each spelling counts once, dotted forms included.
    assert matcher.skill_mentions(
        "C Sharp and C#", ["c#"]
    ) == {"c#": 2}
    assert matcher.skill_mentions(
        "ASP NET, ASP.NET and .NET", [".net"]
    ) == {".net": 3}
    # Both directions: space spelling on the profile, symbol
    # requirement, and the other way round.
    assert matcher.match(["c sharp"], ["c#"])["score"] == 100
    assert matcher.match(["c#"], ["C Sharp"])["score"] == 100
    assert matcher.match(["asp net"], [".net"])["score"] == 100
    assert matcher.match([".net"], ["ASP NET"])["score"] == 100


def test_angularjs_and_nuxt_spellings_extract():
    # "AngularJS", "Nuxt.js" and "NuxtJS" extracted nothing
    # (issue #102), so those postings scored as no-requirements and
    # a profile listing them scored 0, even though "angular.js" ->
    # angular and bare "nuxt" already resolve.
    found = matcher.extract_required_skills(
        "AngularJS migration, Nuxt.js frontend."
    )
    assert found == ["angular", "nuxt"]
    assert matcher.extract_required_skills("NuxtJS") == ["nuxt"]
    # Each spelling counts once, the dotted form included, and the
    # fused "JS" is not a separate javascript requirement.
    assert matcher.skill_mentions(
        "AngularJS, Angular.js and Angular", ["angular"]
    ) == {"angular": 3}
    assert matcher.skill_mentions(
        "Nuxt.js, NuxtJS and Nuxt", ["nuxt"]
    ) == {"nuxt": 3}
    # Both directions: alternate spelling on the profile, canonical
    # requirement, and the other way round.
    assert matcher.match(["angularjs"], ["angular"])["score"] == 100
    assert matcher.match(["angular"], ["AngularJS"])["score"] == 100
    assert matcher.match(["nuxt.js"], ["nuxt"])["score"] == 100
    assert matcher.match(["nuxt"], ["NuxtJS"])["score"] == 100


def test_micro_services_and_web_sockets_split_spellings_extract():
    # "micro-services" / "micro services" and "web sockets" /
    # "web-sockets" extracted nothing, so postings written that way
    # scored as asking for neither skill and a profile listing the
    # split spelling scored 0, even though the fused and singular
    # forms ("microservices", "websocket") already resolve.
    found = matcher.extract_required_skills(
        "Build micro-services talking over web sockets."
    )
    assert found == ["microservices", "websockets"]
    assert matcher.extract_required_skills(
        "micro services, web-sockets"
    ) == ["microservices", "websockets"]
    # The singular split spellings are the same skills too.
    assert matcher.extract_required_skills(
        "one micro service, one web socket"
    ) == ["microservices", "websockets"]
    # Each spelling counts once, hyphenated forms included.
    assert matcher.skill_mentions(
        "microservices, micro-services and micro service",
        ["microservices"],
    ) == {"microservices": 3}
    assert matcher.skill_mentions(
        "websockets, web-sockets and web socket", ["websockets"]
    ) == {"websockets": 3}
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["micro services"], ["microservices"])["score"] == 100
    assert matcher.match(["micro-services"], ["microservices"])["score"] == 100
    assert matcher.match(["microservices"], ["micro service"])["score"] == 100
    assert matcher.match(["web sockets"], ["websockets"])["score"] == 100
    assert matcher.match(["web-sockets"], ["websockets"])["score"] == 100
    assert matcher.match(["websockets"], ["web socket"])["score"] == 100


def test_es_year_spellings_resolve_by_pattern():
    # The yearly aliases stopped at es2024 (issue #104), so "ES2025
    # modules" extracted nothing and a profile listing "es2025"
    # scored 0, even though "ECMAScript 2025" already resolves.
    # Yearly spellings resolve by pattern now, so next year's
    # edition works without another alias edit.
    assert matcher.extract_required_skills("ES2025 modules") == ["javascript"]
    assert matcher.extract_required_skills("ES2026") == ["javascript"]
    assert matcher.extract_required_skills("es2030, ES2015") == ["javascript"]
    # Each yearly spelling counts once, next to the older forms.
    assert matcher.skill_mentions(
        "ES2024, ES2025 and ECMAScript", ["javascript"]
    ) == {"javascript": 3}
    assert matcher.skill_mentions("ES2025 ES2026", ["javascript"]) == {
        "javascript": 2
    }
    # Both directions, profile side included.
    assert matcher.match(["es2025"], ["javascript"])["score"] == 100
    assert matcher.match(["javascript"], ["ES2026"])["score"] == 100
    # The pattern stays sane: editions before the yearly naming
    # started, far-future years, and lookalikes are not javascript.
    assert matcher.extract_required_skills("ES2014") == []
    assert matcher.extract_required_skills("ES2100") == []
    assert matcher.extract_required_skills("es9999 es20255 es25") == []
    assert matcher.match(["es2100"], ["javascript"])["score"] == 0


def test_mongo_db_elastic_search_power_shell_split_spellings_extract():
    # "Mongo DB", "Elastic Search" and "Power Shell" extracted
    # nothing, hyphenated forms included, so postings written that
    # way scored as asking for none of the three and a profile
    # listing the split spelling scored 0, even though the fused
    # forms ("mongodb", "elasticsearch", "powershell") resolve.
    found = matcher.extract_required_skills(
        "Mongo DB, Elastic Search and Power Shell experience."
    )
    assert found == ["elasticsearch", "mongodb", "powershell"]
    assert matcher.extract_required_skills(
        "mongo-db, elastic-search, power-shell"
    ) == ["elasticsearch", "mongodb", "powershell"]
    # Each spelling counts once, hyphenated forms included.
    assert matcher.skill_mentions(
        "mongodb, Mongo DB and mongo-db", ["mongodb"]
    ) == {"mongodb": 3}
    assert matcher.skill_mentions(
        "elasticsearch, Elastic Search and elastic-search",
        ["elasticsearch"],
    ) == {"elasticsearch": 3}
    assert matcher.skill_mentions(
        "powershell, Power Shell and power-shell", ["powershell"]
    ) == {"powershell": 3}
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["mongo db"], ["mongodb"])["score"] == 100
    assert matcher.match(["mongo-db"], ["mongodb"])["score"] == 100
    assert matcher.match(["mongodb"], ["Mongo DB"])["score"] == 100
    assert matcher.match(["elastic search"], ["elasticsearch"])["score"] == 100
    assert matcher.match(["elastic-search"], ["elasticsearch"])["score"] == 100
    assert matcher.match(["power shell"], ["powershell"])["score"] == 100
    assert matcher.match(["power-shell"], ["powershell"])["score"] == 100
    assert matcher.match(["powershell"], ["Power Shell"])["score"] == 100


def test_java_script_and_type_script_split_spellings_extract():
    # "Type Script" extracted nothing and "Java Script" extracted
    # java — the wrong language — so a posting written that way
    # scored a Java profile as a fit and a JavaScript profile as a
    # miss. The fused forms resolve, the split ones never did.
    found = matcher.extract_required_skills(
        "Java Script and Type Script experience."
    )
    assert found == ["javascript", "typescript"]
    assert matcher.extract_required_skills(
        "java-script, type-script"
    ) == ["javascript", "typescript"]
    # The "java" inside "Java Script" is not a separate Java
    # requirement, but a standalone Java next to it still counts.
    assert matcher.extract_required_skills("Java Script and Java") == [
        "java", "javascript",
    ]
    assert matcher.skill_mentions("Java Script", ["java", "javascript"]) == {
        "java": 0, "javascript": 1,
    }
    assert matcher.skill_mentions(
        "JavaScript, Java Script and java-script", ["javascript"]
    ) == {"javascript": 3}
    assert matcher.skill_mentions(
        "TypeScript, Type Script and type-script", ["typescript"]
    ) == {"typescript": 3}
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["java script"], ["javascript"])["score"] == 100
    assert matcher.match(["java-script"], ["javascript"])["score"] == 100
    assert matcher.match(["javascript"], ["Java Script"])["score"] == 100
    assert matcher.match(["java"], ["Java Script"])["score"] == 0
    assert matcher.match(["type script"], ["typescript"])["score"] == 100
    assert matcher.match(["type-script"], ["typescript"])["score"] == 100
    assert matcher.match(["typescript"], ["Type Script"])["score"] == 100


def test_git_hub_and_circle_ci_split_spellings_extract():
    # "Git Hub" extracted git and "Circle CI" extracted ci/cd (the
    # bare-CI alias), so postings written that way scored a git /
    # generic-CI profile as a fit and a github / circleci profile
    # as a miss. The fused forms resolve, the split ones never did.
    found = matcher.extract_required_skills(
        "Git Hub and Circle CI experience."
    )
    assert found == ["circleci", "github"]
    assert matcher.extract_required_skills(
        "git-hub, circle-ci"
    ) == ["circleci", "github"]
    # The split spelling of the Actions feature names it too, the
    # way "GitHub Actions" names github and github actions.
    assert matcher.extract_required_skills("Git Hub Actions") == [
        "github", "github actions",
    ]
    # The "git" in "Git Hub" and the "CI" in "Circle CI" are not
    # separate requirements, but standalone mentions next to them
    # still count.
    assert matcher.extract_required_skills("Git Hub and Git") == [
        "git", "github",
    ]
    assert matcher.extract_required_skills("Circle CI and CI/CD") == [
        "ci/cd", "circleci",
    ]
    assert matcher.skill_mentions("Git Hub", ["git", "github"]) == {
        "git": 0, "github": 1,
    }
    assert matcher.skill_mentions("Circle CI", ["ci/cd", "circleci"]) == {
        "ci/cd": 0, "circleci": 1,
    }
    assert matcher.skill_mentions(
        "GitHub, Git Hub and git-hub", ["github"]
    ) == {"github": 3}
    assert matcher.skill_mentions(
        "CircleCI, Circle CI and circle-ci", ["circleci"]
    ) == {"circleci": 3}
    # Sentence-final split spellings absorb the same way: the dot
    # is punctuation, not part of the component token.
    assert matcher.extract_required_skills("Git Hub.") == ["github"]
    assert matcher.extract_required_skills("Circle CI.") == ["circleci"]
    assert matcher.skill_mentions("Circle CI.", ["ci/cd", "circleci"]) == {
        "ci/cd": 0, "circleci": 1,
    }
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["git hub"], ["github"])["score"] == 100
    assert matcher.match(["git-hub"], ["github"])["score"] == 100
    assert matcher.match(["github"], ["Git Hub"])["score"] == 100
    assert matcher.match(["git"], ["Git Hub"])["score"] == 0
    assert matcher.match(["circle ci"], ["circleci"])["score"] == 100
    assert matcher.match(["circle-ci"], ["circleci"])["score"] == 100
    assert matcher.match(["circleci"], ["Circle CI"])["score"] == 100
    assert matcher.match(["ci/cd"], ["Circle CI"])["score"] == 0


def test_git_lab_and_bit_bucket_split_spellings_extract():
    # "Git Lab" extracted git and "Bit Bucket" extracted nothing,
    # so postings written that way scored a git profile as a fit
    # and a gitlab / bitbucket profile as a miss.
    found = matcher.extract_required_skills(
        "Git Lab and Bit Bucket experience."
    )
    assert found == ["bitbucket", "gitlab"]
    assert matcher.extract_required_skills(
        "git-lab, bit-bucket"
    ) == ["bitbucket", "gitlab"]
    # The "git" in "Git Lab" is not a separate Git requirement,
    # but a standalone Git next to it still counts.
    assert matcher.extract_required_skills("Git Lab and Git") == [
        "git", "gitlab",
    ]
    assert matcher.skill_mentions("Git Lab", ["git", "gitlab"]) == {
        "git": 0, "gitlab": 1,
    }
    assert matcher.skill_mentions(
        "GitLab, Git Lab and git-lab", ["gitlab"]
    ) == {"gitlab": 3}
    assert matcher.skill_mentions(
        "Bitbucket, Bit Bucket and bit-bucket", ["bitbucket"]
    ) == {"bitbucket": 3}
    assert matcher.extract_required_skills("Git Lab.") == ["gitlab"]
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["git lab"], ["gitlab"])["score"] == 100
    assert matcher.match(["git-lab"], ["gitlab"])["score"] == 100
    assert matcher.match(["gitlab"], ["Git Lab"])["score"] == 100
    assert matcher.match(["git"], ["Git Lab"])["score"] == 0
    assert matcher.match(["bit bucket"], ["bitbucket"])["score"] == 100
    assert matcher.match(["bit-bucket"], ["bitbucket"])["score"] == 100
    assert matcher.match(["bitbucket"], ["Bit Bucket"])["score"] == 100


def test_postgre_sql_and_my_sql_split_spellings_extract():
    # "Postgre SQL" and "My SQL" both extracted sql only, so a
    # posting naming either database scored a generic-SQL profile
    # as a fit and a postgresql / mysql profile as a miss.
    found = matcher.extract_required_skills(
        "Postgre SQL and My SQL experience."
    )
    assert found == ["mysql", "postgresql"]
    assert matcher.extract_required_skills(
        "postgre-sql, my-sql"
    ) == ["mysql", "postgresql"]
    # The "sql" in either name is not a separate SQL requirement,
    # but a standalone SQL next to them still counts.
    assert matcher.extract_required_skills("Postgre SQL and SQL") == [
        "postgresql", "sql",
    ]
    assert matcher.extract_required_skills("My SQL and SQL") == [
        "mysql", "sql",
    ]
    assert matcher.skill_mentions(
        "Postgre SQL", ["sql", "postgresql"]
    ) == {"sql": 0, "postgresql": 1}
    assert matcher.skill_mentions("My SQL", ["sql", "mysql"]) == {
        "sql": 0, "mysql": 1,
    }
    assert matcher.skill_mentions(
        "PostgreSQL, Postgre SQL and postgre-sql", ["postgresql"]
    ) == {"postgresql": 3}
    assert matcher.skill_mentions(
        "MySQL, My SQL and my-sql", ["mysql"]
    ) == {"mysql": 3}
    assert matcher.extract_required_skills("Postgre SQL.") == ["postgresql"]
    assert matcher.extract_required_skills("My SQL.") == ["mysql"]
    # Both directions, hyphenated profile spellings included.
    assert matcher.match(["postgre sql"], ["postgresql"])["score"] == 100
    assert matcher.match(["postgre-sql"], ["postgresql"])["score"] == 100
    assert matcher.match(["postgresql"], ["Postgre SQL"])["score"] == 100
    assert matcher.match(["sql"], ["Postgre SQL"])["score"] == 0
    assert matcher.match(["my sql"], ["mysql"])["score"] == 100
    assert matcher.match(["my-sql"], ["mysql"])["score"] == 100
    assert matcher.match(["mysql"], ["My SQL"])["score"] == 100
    assert matcher.match(["sql"], ["My SQL"])["score"] == 0


def test_nest_js_split_spelling_extracts_nestjs():
    # "Nest JS" extracted javascript (the bare js alias), so a
    # posting written that way scored a JavaScript profile as a
    # fit and a nestjs profile as a miss. The fused "NestJS"
    # already resolved.
    assert matcher.extract_required_skills(
        "Nest JS experience."
    ) == ["nestjs"]
    assert matcher.extract_required_skills("nest-js") == ["nestjs"]
    # The "JS" in "Nest JS" is not a separate JavaScript
    # requirement, but a standalone JavaScript next to it counts.
    assert matcher.extract_required_skills(
        "Nest JS and JavaScript"
    ) == ["javascript", "nestjs"]
    assert matcher.skill_mentions(
        "Nest JS", ["javascript", "nestjs"]
    ) == {"javascript": 0, "nestjs": 1}
    assert matcher.skill_mentions(
        "NestJS, Nest JS and nest-js", ["nestjs"]
    ) == {"nestjs": 3}
    assert matcher.extract_required_skills("Nest JS.") == ["nestjs"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["nest js"], ["nestjs"])["score"] == 100
    assert matcher.match(["nest-js"], ["nestjs"])["score"] == 100
    assert matcher.match(["nestjs"], ["Nest JS"])["score"] == 100
    assert matcher.match(["javascript"], ["Nest JS"])["score"] == 0


def test_express_js_split_and_fused_spellings_extract_express():
    # "Express JS" extracted express + javascript (the bare js
    # alias) and fused "ExpressJS" extracted nothing, so a
    # posting written either way scored an express profile as a
    # miss and a javascript profile as a fit.
    assert matcher.extract_required_skills(
        "Express JS experience."
    ) == ["express"]
    assert matcher.extract_required_skills("express-js") == ["express"]
    assert matcher.extract_required_skills("ExpressJS") == ["express"]
    # The "JS" in "Express JS" is not a separate JavaScript
    # requirement, but a standalone JavaScript next to it counts.
    assert matcher.extract_required_skills(
        "Express JS and JavaScript"
    ) == ["express", "javascript"]
    assert matcher.skill_mentions(
        "Express JS", ["javascript", "express"]
    ) == {"javascript": 0, "express": 1}
    assert matcher.skill_mentions(
        "Express, Express JS, express-js and ExpressJS", ["express"]
    ) == {"express": 4}
    assert matcher.extract_required_skills("Express JS.") == ["express"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["express js"], ["express"])["score"] == 100
    assert matcher.match(["express-js"], ["express"])["score"] == 100
    assert matcher.match(["expressjs"], ["express"])["score"] == 100
    assert matcher.match(["express"], ["Express JS"])["score"] == 100
    assert matcher.match(["javascript"], ["Express JS"])["score"] == 0


def test_dynamo_db_split_spelling_extracts_dynamodb():
    # "Dynamo DB" extracted nothing, so a posting written that
    # way asked for no skills and a dynamodb profile scored a
    # miss. The fused "DynamoDB" already resolved.
    assert matcher.extract_required_skills(
        "Dynamo DB experience."
    ) == ["dynamodb"]
    assert matcher.extract_required_skills("dynamo-db") == ["dynamodb"]
    assert matcher.skill_mentions(
        "DynamoDB, Dynamo DB and dynamo-db", ["dynamodb"]
    ) == {"dynamodb": 3}
    assert matcher.extract_required_skills("Dynamo DB.") == ["dynamodb"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["dynamo db"], ["dynamodb"])["score"] == 100
    assert matcher.match(["dynamo-db"], ["dynamodb"])["score"] == 100
    assert matcher.match(["dynamodb"], ["Dynamo DB"])["score"] == 100


def test_big_query_split_spelling_extracts_bigquery():
    # "Big Query" extracted nothing, so a data posting written
    # that way never asked for bigquery and a bigquery profile
    # scored a miss. The fused spelling already resolved.
    assert matcher.extract_required_skills(
        "Big Query experience."
    ) == ["bigquery"]
    assert matcher.extract_required_skills("big-query") == ["bigquery"]
    assert matcher.skill_mentions(
        "BigQuery, Big Query and big-query", ["bigquery"]
    ) == {"bigquery": 3}
    assert matcher.extract_required_skills("Big Query.") == ["bigquery"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["big query"], ["bigquery"])["score"] == 100
    assert matcher.match(["big-query"], ["bigquery"])["score"] == 100
    assert matcher.match(["bigquery"], ["Big Query"])["score"] == 100


def test_sql_lite_split_spelling_extracts_sqlite():
    # "SQL Lite" extracted sql only, so a posting naming the
    # embedded database scored a generic-SQL profile as a fit
    # and a sqlite profile as a miss.
    assert matcher.extract_required_skills(
        "SQL Lite experience."
    ) == ["sqlite"]
    assert matcher.extract_required_skills("sql-lite") == ["sqlite"]
    # The "sql" in the name is not a separate SQL requirement,
    # but a standalone SQL next to it still counts.
    assert matcher.extract_required_skills("SQL Lite and SQL") == [
        "sql", "sqlite",
    ]
    assert matcher.skill_mentions(
        "SQL Lite", ["sql", "sqlite"]
    ) == {"sql": 0, "sqlite": 1}
    assert matcher.skill_mentions(
        "SQLite, SQL Lite and sql-lite", ["sqlite"]
    ) == {"sqlite": 3}
    assert matcher.extract_required_skills("SQL Lite.") == ["sqlite"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["sql lite"], ["sqlite"])["score"] == 100
    assert matcher.match(["sql-lite"], ["sqlite"])["score"] == 100
    assert matcher.match(["sqlite"], ["SQL Lite"])["score"] == 100
    assert matcher.match(["sql"], ["SQL Lite"])["score"] == 0


def test_cloud_watch_split_spelling_extracts_cloudwatch():
    # "Cloud Watch" extracted nothing, so an AWS posting written
    # that way never asked for cloudwatch and a cloudwatch
    # profile scored a miss. The fused spelling already resolved.
    assert matcher.extract_required_skills(
        "Cloud Watch experience."
    ) == ["cloudwatch"]
    assert matcher.extract_required_skills("cloud-watch") == ["cloudwatch"]
    assert matcher.skill_mentions(
        "CloudWatch, Cloud Watch and cloud-watch", ["cloudwatch"]
    ) == {"cloudwatch": 3}
    assert matcher.extract_required_skills("Cloud Watch.") == ["cloudwatch"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["cloud watch"], ["cloudwatch"])["score"] == 100
    assert matcher.match(["cloud-watch"], ["cloudwatch"])["score"] == 100
    assert matcher.match(["cloudwatch"], ["Cloud Watch"])["score"] == 100


def test_open_search_split_spelling_extracts_opensearch():
    # "Open Search" extracted nothing, unlike "Elastic Search"
    # which already resolves, so a posting written that way
    # never asked for opensearch. The fused spelling resolved.
    assert matcher.extract_required_skills(
        "Open Search experience."
    ) == ["opensearch"]
    assert matcher.extract_required_skills("open-search") == ["opensearch"]
    assert matcher.skill_mentions(
        "OpenSearch, Open Search and open-search", ["opensearch"]
    ) == {"opensearch": 3}
    assert matcher.extract_required_skills("Open Search.") == ["opensearch"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["open search"], ["opensearch"])["score"] == 100
    assert matcher.match(["open-search"], ["opensearch"])["score"] == 100
    assert matcher.match(["opensearch"], ["Open Search"])["score"] == 100


def test_data_bricks_split_spelling_extracts_databricks():
    # "Data Bricks" extracted nothing, so a data posting
    # written that way never asked for databricks and a
    # databricks profile scored a miss. Fused already resolved.
    assert matcher.extract_required_skills(
        "Data Bricks experience."
    ) == ["databricks"]
    assert matcher.extract_required_skills("data-bricks") == ["databricks"]
    assert matcher.skill_mentions(
        "Databricks, Data Bricks and data-bricks", ["databricks"]
    ) == {"databricks": 3}
    assert matcher.extract_required_skills("Data Bricks.") == ["databricks"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["data bricks"], ["databricks"])["score"] == 100
    assert matcher.match(["data-bricks"], ["databricks"])["score"] == 100
    assert matcher.match(["databricks"], ["Data Bricks"])["score"] == 100


def test_snow_flake_split_spelling_extracts_snowflake():
    # "Snow Flake" extracted nothing, so a warehouse posting
    # written that way never asked for snowflake. The fused
    # spelling already resolved.
    assert matcher.extract_required_skills(
        "Snow Flake experience."
    ) == ["snowflake"]
    assert matcher.extract_required_skills("snow-flake") == ["snowflake"]
    assert matcher.skill_mentions(
        "Snowflake, Snow Flake and snow-flake", ["snowflake"]
    ) == {"snowflake": 3}
    assert matcher.extract_required_skills("Snow Flake.") == ["snowflake"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["snow flake"], ["snowflake"])["score"] == 100
    assert matcher.match(["snow-flake"], ["snowflake"])["score"] == 100
    assert matcher.match(["snowflake"], ["Snow Flake"])["score"] == 100


def test_duck_db_split_spelling_extracts_duckdb():
    # "Duck DB" extracted nothing, so an analytics posting
    # written that way never asked for duckdb. The fused
    # spelling already resolved.
    assert matcher.extract_required_skills(
        "Duck DB experience."
    ) == ["duckdb"]
    assert matcher.extract_required_skills("duck-db") == ["duckdb"]
    assert matcher.extract_required_skills("duck_db") == ["duckdb"]
    assert matcher.skill_mentions(
        "DuckDB, Duck DB and duck-db", ["duckdb"]
    ) == {"duckdb": 3}
    assert matcher.extract_required_skills("Duck DB.") == ["duckdb"]
    # The component words on their own are not the database.
    assert matcher.extract_required_skills("duck") == []
    assert matcher.extract_required_skills("db") == []
    assert matcher.extract_required_skills("Duck DB and duck") == ["duckdb"]
    # Both directions, hyphenated profile spelling included.
    assert matcher.match(["duck db"], ["duckdb"])["score"] == 100
    assert matcher.match(["duck-db"], ["duckdb"])["score"] == 100
    assert matcher.match(["duckdb"], ["Duck DB"])["score"] == 100
