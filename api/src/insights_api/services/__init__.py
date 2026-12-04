"""Application services: the code between HTTP routers and the database.

Routers and the seed script both go through these functions, so seeded data
passes the same gate, pipeline and audit trail as an upload through the API.
"""
