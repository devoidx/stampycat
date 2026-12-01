from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Album, Item
from ..schemas import AlbumIn, AlbumOut

router = APIRouter(prefix="/api/albums", tags=["albums"])


def _with_count(db: Session, album: Album) -> AlbumOut:
    out = AlbumOut.model_validate(album)
    out.item_count = db.scalar(select(func.count(Item.id)).where(Item.album_id == album.id)) or 0
    return out


@router.get("", response_model=list[AlbumOut])
def list_albums(db: Session = Depends(get_db)):
    return [_with_count(db, a) for a in db.scalars(select(Album).order_by(Album.name)).all()]


@router.post("", response_model=AlbumOut, status_code=201)
def create_album(body: AlbumIn, db: Session = Depends(get_db)):
    album = Album(name=body.name.strip(), description=body.description)
    db.add(album)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An album with that name already exists") from exc
    return _with_count(db, album)


@router.put("/{album_id}", response_model=AlbumOut)
def update_album(album_id: int, body: AlbumIn, db: Session = Depends(get_db)):
    album = db.get(Album, album_id)
    if not album:
        raise HTTPException(404, "Album not found")
    album.name, album.description = body.name.strip(), body.description
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An album with that name already exists") from exc
    return _with_count(db, album)


@router.delete("/{album_id}", status_code=204)
def delete_album(album_id: int, db: Session = Depends(get_db)):
    """Deletes the album only; its items stay in the collection, unfiled."""
    album = db.get(Album, album_id)
    if not album:
        raise HTTPException(404, "Album not found")
    for item in album.items:
        item.album_id = None
    db.delete(album)
    db.commit()
