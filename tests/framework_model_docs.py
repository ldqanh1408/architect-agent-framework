"""Official documentation of the framework models (P06-66, SPEC_25 S25.62).

Shipped code names a model's documentation by ``doc_key`` only (P09-07: no address in shipped code). The addresses live
here, each on an official host of its framework. A family module ``stage1_models_<family>.py`` (CF-63..70) adds its
keys to ``DOCS`` and its hosts to ``OFFICIAL_HOSTS`` in the same change.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Iterable, Mapping
from urllib.parse import urlsplit

from architect_framework.application.stages.stage1_models import FrameworkModel

STAGES = Path(__file__).resolve().parents[1] / "architect_framework" / "application" / "stages"

# doc_key -> https address of the official page.
DOCS: dict[str, str] = {
    # web_js (P06-67, S25.63). express.app_get_setting and express.mount document rules of the Express models.
    "node.http_server": "https://nodejs.org/api/http.html#httpcreateserveroptions-requestlistener",
    "express.route": "https://expressjs.com/en/guide/routing.html",
    "express.route_chain": "https://expressjs.com/en/guide/routing.html#app-route",
    "express.app_get_setting": "https://expressjs.com/en/api.html#app.get",
    "express.mount": "https://expressjs.com/en/api.html#app.use",
    "nestjs.controller": "https://docs.nestjs.com/controllers",
    "nextjs.app_route": "https://nextjs.org/docs/app/api-reference/file-conventions/route",
    "nextjs.pages_api": "https://nextjs.org/docs/pages/building-your-application/routing/api-routes",
    "sveltekit.server": "https://svelte.dev/docs/kit/routing#server",
    "astro.endpoint": "https://docs.astro.build/en/guides/endpoints/",
    # web_python (P06-68, S25.64). fastapi.include_router and flask.register_blueprint document the prefix rules.
    "fastapi.route": "https://fastapi.tiangolo.com/tutorial/first-steps/",
    "fastapi.api_route": "https://fastapi.tiangolo.com/reference/apirouter/#fastapi.APIRouter.api_route",
    "fastapi.include_router": "https://fastapi.tiangolo.com/tutorial/bigger-applications/",
    "flask.route": "https://flask.palletsprojects.com/en/stable/quickstart/#http-methods",
    "flask.method_route": "https://flask.palletsprojects.com/en/stable/api/#flask.Flask.get",
    "flask.add_url_rule": "https://flask.palletsprojects.com/en/stable/api/#flask.Flask.add_url_rule",
    "flask.register_blueprint": "https://flask.palletsprojects.com/en/stable/blueprints/",
    "django.urlconf": "https://docs.djangoproject.com/en/stable/topics/http/urls/",
    # web_jvm (P06-68, S25.64)
    "spring.mapping": (
        "https://docs.spring.io/spring-framework/reference/web/webmvc/mvc-controller/ann-requestmapping.html"
    ),
    "spring.request_mapping": (
        "https://docs.spring.io/spring-framework/docs/current/javadoc-api/"
        "org/springframework/web/bind/annotation/RequestMapping.html"
    ),
    # web_dotnet (P06-68, S25.64). aspnetcore.route_groups documents the MapGroup prefix rule.
    "aspnetcore.controller": (
        "https://learn.microsoft.com/en-us/aspnet/core/mvc/controllers/routing#attribute-routing-for-rest-apis"
    ),
    "aspnetcore.conventional": (
        "https://learn.microsoft.com/en-us/aspnet/core/mvc/controllers/routing#conventional-routing"
    ),
    "aspnetcore.minimal": "https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/route-handlers",
    "aspnetcore.route_groups": (
        "https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/route-handlers#route-groups"
    ),
    "aspnet.attribute_routing": (
        "https://learn.microsoft.com/en-us/aspnet/web-api/overview/web-api-routing-and-actions/"
        "attribute-routing-in-web-api-2"
    ),
    "aspnet.conventional": (
        "https://learn.microsoft.com/en-us/aspnet/web-api/overview/web-api-routing-and-actions/"
        "routing-in-aspnet-web-api"
    ),
    # web_go (P06-69, S25.65). chi.mount documents the Mount prefix rule.
    "nethttp.mux": "https://pkg.go.dev/net/http#hdr-Patterns-ServeMux",
    "gin.route": "https://gin-gonic.com/en/docs/examples/http-method/",
    "gin.group": "https://gin-gonic.com/en/docs/examples/grouping-routes/",
    "chi.route": "https://go-chi.io/#/pages/routing",
    "chi.mount": "https://go-chi.io/#/pages/routing?id=subrouters",
    "echo.route": "https://echo.labstack.com/docs/routing",
    "fiber.route": "https://docs.gofiber.io/guide/routing",
    # web_rust (P06-69, S25.65). axum.nest documents the nest prefix rule.
    "axum.route": "https://docs.rs/axum/latest/axum/routing/struct.Router.html#method.route",
    "axum.nest": "https://docs.rs/axum/latest/axum/routing/struct.Router.html#method.nest",
    # web_php (P06-69, S25.65). laravel.api_prefix documents the /api prefix of routes/api.php.
    "laravel.route": "https://laravel.com/docs/routing",
    "laravel.api_prefix": "https://laravel.com/docs/routing#api-routes",
    "laravel.resource": "https://laravel.com/docs/controllers#resource-controllers",
    "wordpress.rest_route": "https://developer.wordpress.org/reference/functions/register_rest_route/",
    "wordpress.rest_server": "https://developer.wordpress.org/rest-api/extending-the-rest-api/routes-and-endpoints/",
    # web_ruby (P06-69, S25.65). rails.member documents the member / collection rule.
    "rails.route": "https://guides.rubyonrails.org/routing.html#non-resourceful-routes",
    "rails.root": "https://guides.rubyonrails.org/routing.html#using-root",
    "rails.mount": "https://guides.rubyonrails.org/routing.html#routing-to-rack-applications",
    "rails.resources": "https://guides.rubyonrails.org/routing.html#crud-verbs-and-actions",
    "rails.member": "https://guides.rubyonrails.org/routing.html#adding-more-restful-routes",
    # db_python (P06-70, S25.66)
    "sqlalchemy.table": "https://docs.sqlalchemy.org/en/20/core/metadata.html",
    "sqlalchemy.declarative": "https://docs.sqlalchemy.org/en/20/orm/declarative_tables.html",
    "sqlmodel.table": "https://sqlmodel.tiangolo.com/tutorial/create-db-and-table/",
    "flask_sqlalchemy.model": "https://flask-sqlalchemy.palletsprojects.com/en/stable/models/",
    "django.model": "https://docs.djangoproject.com/en/stable/ref/models/options/#db-table",
    # db_jvm (P06-70, S25.66)
    "jpa.table": "https://jakarta.ee/specifications/persistence/3.1/apidocs/jakarta.persistence/jakarta/persistence/table",
    "jpa.entity": "https://jakarta.ee/specifications/persistence/3.1/apidocs/jakarta.persistence/jakarta/persistence/entity",
    "jpa.embeddable": (
        "https://jakarta.ee/specifications/persistence/3.1/apidocs/jakarta.persistence/jakarta/persistence/embeddable"
    ),
    "spring_data.repository": "https://docs.spring.io/spring-data/jpa/reference/repositories/definition.html",
    # db_dotnet (P06-70, S25.66)
    "efcore.table_name": "https://learn.microsoft.com/en-us/ef/core/modeling/entity-types#table-name",
    "efcore.table_attribute": "https://learn.microsoft.com/en-us/ef/core/modeling/entity-properties#column-names",
    "ef6.table_name": "https://learn.microsoft.com/en-us/ef/ef6/modeling/code-first/conventions/built-in",
    "laravel.eloquent_table": "https://laravel.com/docs/12.x/eloquent#table-names",
    "laravel.migration_columns": "https://laravel.com/docs/12.x/migrations#available-column-types",
    "activerecord.table_name": "https://guides.rubyonrails.org/active_record_basics.html#overriding-the-naming-conventions",
    "rails.create_table": "https://guides.rubyonrails.org/active_record_migrations.html#creating-a-table",
    "gorm.table_name": "https://gorm.io/docs/conventions.html",
    "gorm.model": "https://gorm.io/docs/models.html",
    "diesel.table": "https://docs.rs/diesel/latest/diesel/macro.table.html",
    "diesel.entity": "https://docs.rs/diesel/latest/diesel/prelude/derive.Identifiable.html",
    "typeorm.entity": "https://typeorm.io/docs/help/decorator-reference/#entity",
    "sequelize.model": "https://sequelize.org/docs/v6/core-concepts/model-basics/#table-name-inference",
    "mongoose.collection": "https://mongoosejs.com/docs/guide.html#collection",
    "fetch.call": "https://developer.mozilla.org/en-US/docs/Web/API/Window/fetch",
    "axios.call": "https://axios-http.com/docs/req_config",
    "angular.httpclient": "https://angular.dev/api/common/http/HttpClient",
    "jquery.ajax": "https://api.jquery.com/jQuery.ajax/",
    "angularjs.http": "https://docs.angularjs.org/api/ng/service/$http",
    "node.http_request": "https://nodejs.org/api/http.html#httprequesturl-options-callback",
    "requests.call": "https://requests.readthedocs.io/en/latest/user/quickstart/",
    "httpx.call": "https://www.python-httpx.org/advanced/clients/",
    "urllib.call": "https://docs.python.org/3/library/urllib.request.html",
    "spring.resttemplate": "https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-resttemplate",
    "spring.restclient": "https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-restclient",
    "spring.webclient": "https://docs.spring.io/spring-framework/reference/web/webflux-webclient/client-builder.html",
    "spring.http_interface": "https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-http-interface",
    "jdk.httpclient": "https://docs.oracle.com/en/java/javase/25/docs/api/java.net.http/java/net/http/HttpRequest.html",
    "dotnet.httpclient": "https://learn.microsoft.com/en-us/dotnet/api/system.net.http.httpclient",
    "nethttp.client": "https://pkg.go.dev/net/http#Client",
    "reqwest.call": "https://docs.rs/reqwest/latest/reqwest/",
    "laravel.http": "https://laravel.com/docs/12.x/http-client",
    "wordpress.remote": "https://developer.wordpress.org/reference/functions/wp_remote_request/",
    "php.stream": "https://www.php.net/manual/en/function.file-get-contents.php",
    "ruby.nethttp": "https://docs.ruby-lang.org/en/master/Net/HTTP.html",
    "swift.urlsession": "https://developer.apple.com/documentation/foundation/urlsession",
    # views (P06-73, S25.69)
    "react_router.objects": "https://reactrouter.com/start/data/routing",
    "react_router.jsx": "https://reactrouter.com/start/declarative/routing",
    "react_router.framework": "https://reactrouter.com/start/framework/routing",
    "vue_router.routes": "https://router.vuejs.org/guide/",
    "angular.routes": "https://angular.dev/guide/routing/define-routes",
    "angularjs.routes": "https://docs.angularjs.org/api/ngRoute/provider/$routeProvider",
    "nextjs.app_page": "https://nextjs.org/docs/app/api-reference/file-conventions/page",
    "nextjs.pages_page": "https://nextjs.org/docs/pages/building-your-application/routing/pages-and-layouts",
    "sveltekit.page": "https://svelte.dev/docs/kit/routing#page-page-svelte",
    "astro.page": "https://docs.astro.build/en/basics/astro-pages/",
    "htmx.attribute": "https://htmx.org/docs/#ajax",
    "pinia.store": "https://pinia.vuejs.org/core-concepts/",
    "svelte.store": "https://svelte.dev/docs/svelte/stores",
    # messaging (P06-74, S25.70)
    "spring_kafka.listener": (
        "https://docs.spring.io/spring-kafka/reference/kafka/receiving-messages/listener-annotation.html"
    ),
    "spring_kafka.template": "https://docs.spring.io/spring-kafka/reference/kafka/sending-messages.html",
    "spring_amqp.listener": (
        "https://docs.spring.io/spring-amqp/reference/amqp/receiving-messages/async-annotation-driven.html"
    ),
    "spring_amqp.template": "https://docs.spring.io/spring-amqp/reference/amqp/sending-messages.html",
    "nestjs.pattern": "https://docs.nestjs.com/microservices/basics#request-response",
    "nestjs.client_proxy": "https://docs.nestjs.com/microservices/basics#client",
    # auth (P06-74, S25.70)
    "spring_security.method": (
        "https://docs.spring.io/spring-security/reference/servlet/authorization/method-security.html"
    ),
    "aspnetcore.authorize": "https://learn.microsoft.com/en-us/aspnet/core/security/authorization/simple",
    "aspnetcore.allow_anonymous": (
        "https://learn.microsoft.com/en-us/aspnet/core/security/authorization/simple#allow-anonymous-access"
    ),
    "aspnetcore.require_authorization": (
        "https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/security"
    ),
    "aspnetcore.minimal_allow_anonymous": (
        "https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/security#allow-anonymous"
    ),
    "nestjs.guards": "https://docs.nestjs.com/guards",
    "fastapi.security": "https://fastapi.tiangolo.com/tutorial/security/",
    "laravel.auth_middleware": "https://laravel.com/docs/authentication#protecting-routes",
    # infra (P06-80, S25.53)
    "terraform.resource": "https://developer.hashicorp.com/terraform/language/resources",
    "terraform.data": "https://developer.hashicorp.com/terraform/language/data-sources",
    # bound surface models (P08-22, SPEC_21 S21.2)
    "zustand.store": "https://zustand.docs.pmnd.rs/getting-started/introduction",
    "argparse.subparser": "https://docs.python.org/3/library/argparse.html#sub-commands",
    "airflow.dag": "https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html",
}
# framework -> the hosts its official documentation is served from.
OFFICIAL_HOSTS: dict[str, tuple[str, ...]] = {
    "web_js": ("nodejs.org", "expressjs.com", "docs.nestjs.com", "nextjs.org", "svelte.dev", "docs.astro.build"),
    "web_python": ("fastapi.tiangolo.com", "flask.palletsprojects.com", "docs.djangoproject.com"),
    "web_jvm": ("docs.spring.io",),
    "web_dotnet": ("learn.microsoft.com",),
    "web_go": ("pkg.go.dev", "gin-gonic.com", "go-chi.io", "echo.labstack.com", "docs.gofiber.io"),
    "web_rust": ("docs.rs",),
    "web_php": ("laravel.com", "developer.wordpress.org"),
    "web_ruby": ("guides.rubyonrails.org",),
    "db_python": (
        "docs.sqlalchemy.org",
        "sqlmodel.tiangolo.com",
        "flask-sqlalchemy.palletsprojects.com",
        "docs.djangoproject.com",
    ),
    "db_jvm": ("jakarta.ee", "docs.spring.io"),
    "db_dotnet": ("learn.microsoft.com",),
    "db_php": ("laravel.com",),
    "db_ruby": ("guides.rubyonrails.org",),
    "db_go": ("gorm.io",),
    "db_rust": ("docs.rs",),
    "db_js": ("typeorm.io", "sequelize.org", "mongoosejs.com"),
    "client": (
        "developer.mozilla.org", "axios-http.com", "angular.dev", "api.jquery.com", "docs.angularjs.org", "nodejs.org",
        "requests.readthedocs.io", "www.python-httpx.org", "docs.python.org", "docs.spring.io", "docs.oracle.com",
        "learn.microsoft.com", "pkg.go.dev", "docs.rs", "laravel.com", "developer.wordpress.org", "www.php.net",
        "docs.ruby-lang.org", "developer.apple.com",
    ),
    "views": (
        "reactrouter.com",
        "router.vuejs.org",
        "angular.dev",
        "docs.angularjs.org",
        "nextjs.org",
        "svelte.dev",
        "docs.astro.build",
        "htmx.org",
        "pinia.vuejs.org",
    ),
    "messaging": ("docs.spring.io", "docs.nestjs.com"),
    "auth": ("docs.spring.io", "learn.microsoft.com", "docs.nestjs.com", "fastapi.tiangolo.com", "laravel.com"),
    "infra": ("developer.hashicorp.com",),
    "state_js": ("zustand.docs.pmnd.rs",),
    "cli_python": ("docs.python.org",),
    "data_python": ("airflow.apache.org",),
}
# doc_key prefix -> the one official host of that framework, inside a family that spans several (web_js).
DOC_KEY_HOSTS: dict[str, str] = {
    "node.": "nodejs.org",
    "express.": "expressjs.com",
    "nestjs.": "docs.nestjs.com",
    "nextjs.": "nextjs.org",
    "sveltekit.": "svelte.dev",
    "astro.": "docs.astro.build",
    "fastapi.": "fastapi.tiangolo.com",
    "flask.": "flask.palletsprojects.com",
    "django.": "docs.djangoproject.com",
    "spring.": "docs.spring.io",
    "aspnetcore.": "learn.microsoft.com",
    "aspnet.": "learn.microsoft.com",
    "nethttp.": "pkg.go.dev",
    "gin.": "gin-gonic.com",
    "chi.": "go-chi.io",
    "echo.": "echo.labstack.com",
    "fiber.": "docs.gofiber.io",
    "axum.": "docs.rs",
    "gorm.": "gorm.io",
    "diesel.": "docs.rs",
    "typeorm.": "typeorm.io",
    "sequelize.": "sequelize.org",
    "mongoose.": "mongoosejs.com",
    "fetch.": "developer.mozilla.org",
    "axios.": "axios-http.com",
    "angular.": "angular.dev",
    "jquery.": "api.jquery.com",
    "angularjs.": "docs.angularjs.org",
    "requests.": "requests.readthedocs.io",
    "httpx.": "www.python-httpx.org",
    "urllib.": "docs.python.org",
    "jdk.": "docs.oracle.com",
    "dotnet.": "learn.microsoft.com",
    "reqwest.": "docs.rs",
    "php.": "www.php.net",
    "ruby.": "docs.ruby-lang.org",
    "swift.": "developer.apple.com",
    "laravel.": "laravel.com",
    "wordpress.": "developer.wordpress.org",
    "rails.": "guides.rubyonrails.org",
    "activerecord.": "guides.rubyonrails.org",
    "sqlalchemy.": "docs.sqlalchemy.org",
    "sqlmodel.": "sqlmodel.tiangolo.com",
    "flask_sqlalchemy.": "flask-sqlalchemy.palletsprojects.com",
    "jpa.": "jakarta.ee",
    "spring_data.": "docs.spring.io",
    "efcore.": "learn.microsoft.com",
    "ef6.": "learn.microsoft.com",
    "react_router.": "reactrouter.com",
    "vue_router.": "router.vuejs.org",
    "svelte.": "svelte.dev",
    "htmx.": "htmx.org",
    "pinia.": "pinia.vuejs.org",
    "spring_kafka.": "docs.spring.io",
    "spring_amqp.": "docs.spring.io",
    "spring_security.": "docs.spring.io",
    "terraform.": "developer.hashicorp.com",
    "zustand.": "zustand.docs.pmnd.rs",
    "argparse.": "docs.python.org",
    "airflow.": "airflow.apache.org",
}


def family_modules() -> list[str]:
    """The module names of the framework model families shipped in Stage 1."""
    return sorted(f"architect_framework.application.stages.{p.stem}" for p in STAGES.glob("stage1_models_*.py"))


def real_models() -> tuple[FrameworkModel, ...]:
    """Every model the shipped families define (``MODELS`` of each ``stage1_models_<family>``)."""
    models: list[FrameworkModel] = []
    for name in family_modules():
        models.extend(importlib.import_module(name).MODELS)
    return tuple(models)


def doc_problems(
    models: Iterable[FrameworkModel],
    docs: Mapping[str, str] = DOCS,
    hosts: Mapping[str, tuple[str, ...]] = OFFICIAL_HOSTS,
) -> list[str]:
    """Why a model's documentation is not an https page on an official host of its framework; empty when it is."""
    problems: list[str] = []
    for model in models:
        address = docs.get(model.doc_key)
        if address is None:
            problems.append(f"{model.model_id}: doc_key {model.doc_key!r} is not in DOCS")
            continue
        parts = urlsplit(address)
        if parts.scheme != "https":
            problems.append(f"{model.model_id}: {address} is not https")
        if parts.hostname not in hosts.get(model.framework, ()):
            problems.append(f"{model.model_id}: {parts.hostname} is not an official host of {model.framework}")
    return problems


__all__ = ["DOCS", "DOC_KEY_HOSTS", "OFFICIAL_HOSTS", "doc_problems", "family_modules", "real_models"]
