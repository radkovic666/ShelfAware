from pydantic import BaseModel
from typing import Optional

class Shelf(BaseModel):
    id: Optional[int] = None
    name: str
    
    class Config:
        from_attributes = True

class Product(BaseModel):
    id: Optional[int] = None
    barcode: str
    name: str
    shelf_id: int
    shelf_name: Optional[str] = None
    
    class Config:
        from_attributes = True

class ProductLookup(BaseModel):
    barcode: str

class ShelfCreate(BaseModel):
    name: str

class ProductCreate(BaseModel):
    barcode: str
    name: str
    shelf_id: int