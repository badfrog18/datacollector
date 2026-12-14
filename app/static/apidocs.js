"use strict";
// OpenAPI-Doku (Swagger UI, lokal ausgeliefert – keine externen Quellen wegen CSP)
window.ui = SwaggerUIBundle({
  url: "/api/v1/openapi.json",
  dom_id: "#swagger",
  deepLinking: true,
  tryItOutEnabled: false,
  persistAuthorization: false,
  // Aufrufe aus der Seite selbst: wie die Oberfläche mit X-DC (CSRF-Schutz), Sitzung per Cookie
  requestInterceptor: req => { req.headers["X-DC"] = "1"; return req; },
});
