from sqlalchemy.orm import Session
from .models import Company, Executive
from .agents.prompts import EXECUTIVES

def seed_defaults(db: Session):
    if not db.query(Company).first():
        db.add(Company(
            name="Neurotechnology Venture",
            mission="Build scientifically rigorous neurotechnology, beginning with epilepsy-focused applications.",
            strategic_context="Early-stage venture. Initial focus is discovery and a defensible proof of concept.",
        ))
    for role, data in EXECUTIVES.items():
        if not db.query(Executive).filter_by(role=role).first():
            db.add(Executive(role=role, title=data["title"], mandate=data["mandate"], system_instruction=data["prompt"]))
    db.commit()
