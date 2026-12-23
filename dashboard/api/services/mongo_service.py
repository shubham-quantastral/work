"""
Direct pymongo access for the collections that aren't Django models
(account_holders, logics). Users, permissions and the rest of the Django
data are stored in the same MongoDB database through the Django ORM
(django-mongodb-backend).
"""

import logging

from bson import ObjectId
from bson.errors import InvalidId
from django.conf import settings
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

BROKER_CHOICES = ("zerodha", "dhan", "motilal", "ac_aggarwal")


class MongoNotConfiguredError(Exception):
    """Raised when MONGO_URI is not set but a Mongo write was attempted."""

    pass

_client: MongoClient | None = None


def get_mongo_client() -> MongoClient | None:
    """Lazily create a single shared MongoClient. Returns None if MONGO_URI is unset."""
    global _client
    if not settings.MONGO_URI:
        return None
    if _client is None:
        _client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=5000)
    return _client


# ---------------------------------------------------------------------------
# Account Holders — name / account_id / broker, stored only in MongoDB
# ---------------------------------------------------------------------------

def _serialize_holder(doc: dict) -> dict:
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    return doc


def get_account_holders_collection():
    client = get_mongo_client()
    if client is None:
        return None
    return client[settings.MONGO_DB_NAME]["account_holders"]


def list_account_holders() -> list[dict]:
    collection = get_account_holders_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")
    return [_serialize_holder(doc) for doc in collection.find().sort("account_holder_name", 1)]


def create_account_holder(account_holder_name: str, account_id: str, broker: str) -> dict:
    collection = get_account_holders_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    doc = {
        "account_holder_name": account_holder_name,
        "account_id": account_id,
        "broker": broker,
    }
    result = collection.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _serialize_holder(doc)


def update_account_holder(holder_id: str, fields: dict) -> dict | None:
    collection = get_account_holders_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    try:
        object_id = ObjectId(holder_id)
    except InvalidId:
        raise ValueError(f"Invalid account holder id: {holder_id}")

    doc = collection.find_one_and_update(
        {"_id": object_id},
        {"$set": fields},
        return_document=ReturnDocument.AFTER,
    )
    return _serialize_holder(doc) if doc else None


def delete_account_holder(holder_id: str) -> bool:
    collection = get_account_holders_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    try:
        object_id = ObjectId(holder_id)
    except InvalidId:
        raise ValueError(f"Invalid account holder id: {holder_id}")

    result = collection.delete_one({"_id": object_id})
    return result.deleted_count > 0


# ---------------------------------------------------------------------------
# Logics — logic_id / name / description / account_ids, stored only in MongoDB
# ---------------------------------------------------------------------------

def get_logics_collection():
    client = get_mongo_client()
    if client is None:
        return None
    return client[settings.MONGO_DB_NAME]["logics"]


def list_logics() -> list[dict]:
    collection = get_logics_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")
    return [_serialize_holder(doc) for doc in collection.find().sort("logic_name", 1)]


def create_logic(logic_id: str, logic_name: str, description: str, account_ids: list[str]) -> dict:
    collection = get_logics_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    if collection.find_one({"logic_id": logic_id}):
        raise ValueError(f"A logic with logic_id '{logic_id}' already exists.")

    doc = {
        "logic_id": logic_id,
        "logic_name": logic_name,
        "description": description,
        "account_ids": account_ids,
    }
    result = collection.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _serialize_holder(doc)


def update_logic(doc_id: str, fields: dict) -> dict | None:
    collection = get_logics_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    try:
        object_id = ObjectId(doc_id)
    except InvalidId:
        raise ValueError(f"Invalid logic id: {doc_id}")

    if "logic_id" in fields:
        existing = collection.find_one({"logic_id": fields["logic_id"]})
        if existing and str(existing["_id"]) != doc_id:
            raise ValueError(f"A logic with logic_id '{fields['logic_id']}' already exists.")

    doc = collection.find_one_and_update(
        {"_id": object_id},
        {"$set": fields},
        return_document=ReturnDocument.AFTER,
    )
    return _serialize_holder(doc) if doc else None


def delete_logic(doc_id: str) -> bool:
    collection = get_logics_collection()
    if collection is None:
        raise MongoNotConfiguredError("MONGO_URI is not configured.")

    try:
        object_id = ObjectId(doc_id)
    except InvalidId:
        raise ValueError(f"Invalid logic id: {doc_id}")

    result = collection.delete_one({"_id": object_id})
    return result.deleted_count > 0
