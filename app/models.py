from sqlalchemy import create_engine, Column, Integer, String, Boolean, Float, DateTime, ForeignKey, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
from typing import List
import uuid

Base = declarative_base()

class PlayerDB(Base):
    __tablename__ = "players"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(50), unique=True, nullable=False)
    stack = Column(Integer, default=1000)
    hands_played = Column(Integer, default=0)
    wins = Column(Integer, default=0)
    total_winnings = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    hands = relationship("HandHistory", back_populates="player")

class GameSession(Base):
    __tablename__ = "game_sessions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_name = Column(String(100), default="Default Session")
    small_blind = Column(Integer, default=5)
    big_blind = Column(Integer, default=10)
    min_increment = Column(Integer, default=5)
    pot = Column(Integer, default=0)
    hand_number = Column(Integer, default=0)
    dealer_seat = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    active = Column(Boolean, default=True)

    # Relationships
    players = relationship("PlayerDB", secondary="session_players")
    hands = relationship("HandHistory", back_populates="session")

class SessionPlayers(Base):
    __tablename__ = "session_players"

    session_id = Column(String, ForeignKey("game_sessions.id"), primary_key=True)
    player_id = Column(String, ForeignKey("players.id"), primary_key=True)

class HandHistory(Base):
    __tablename__ = "hand_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, ForeignKey("game_sessions.id"), nullable=False)
    player_id = Column(String, ForeignKey("players.id"), nullable=False)
    hand_number = Column(Integer, nullable=False)
    seat = Column(Integer)
    bet = Column(Integer, default=0)
    folded = Column(Boolean, default=False)
    hole_cards = Column(Text)  # JSON string for cards
    winnings = Column(Integer, default=0)
    timestamp = Column(DateTime, default=datetime.utcnow)

    # Relationships
    player = relationship("PlayerDB", back_populates="hands")
    session = relationship("GameSession", back_populates="hands")

# Database setup
SQLALCHEMY_DATABASE_URL = "sqlite:///./poker.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Create tables
Base.metadata.create_all(bind=engine)
