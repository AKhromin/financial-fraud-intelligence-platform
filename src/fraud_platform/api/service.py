"""A score, its input, evidence and optional alert are a single commit."""

from sqlalchemy import Connection

from fraud_platform.api import repository
from fraud_platform.api.schemas import Context, Payment, ReplayKey, Score
from fraud_platform.api.scoring import Model


def score(db: Connection, model: Model, request: Payment | ReplayKey) -> Score:
    context: Context = "api"
    source = None
    if isinstance(request, ReplayKey):
        if model.version != request.model_version:
            raise repository.Conflict("Replay was started with a different model version")
        context = "replay"
        source = request.source_row_id
        payment = repository.replay_payment(db, request)
    else:
        payment = request
    transaction_id = repository.identify(db, payment, context, source)
    existing = repository.prediction(db, transaction_id, model.version, reused=True)
    if existing:
        return existing
    features = repository.features_for(db, transaction_id)
    decision = model.decide(features)
    return repository.persist(
        db, transaction_id, context, model, features, decision, repository.rules(db)
    )
