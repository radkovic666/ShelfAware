from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel
import uvicorn
import sqlite3
import csv
from io import StringIO
import json

from database import get_db, init_db
from auth import verify_password, get_password_hash, get_current_user, require_admin, require_user

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    init_db()
    yield
    # Shutdown (if needed)
    pass

app = FastAPI(title="Warehouse Scanner System", lifespan=lifespan)
# Use a strong secret in production (store in environment variable)
app.add_middleware(SessionMiddleware, secret_key="CHANGE_THIS_SECRET_KEY_NOW!")

templates = Jinja2Templates(directory="templates", auto_reload=True)

# Добавете това след templates = Jinja2Templates(directory="templates")
def from_json(value):
    import json
    try:
        return json.loads(value)
    except:
        return {}

templates.env.filters['from_json'] = from_json

# ---------- Helper: Audit Log ----------
def log_action(request: Request, action: str, details: dict = None):
    user = get_current_user(request)
    if not user:
        return
    
    # Трансформиране на ID-та в имена преди запис
    if details:
        with get_db() as conn:
            # Ако има product_id, добави product_name
            if 'product_id' in details:
                product = conn.execute(
                    "SELECT name FROM products WHERE id = ?", 
                    (details['product_id'],)
                ).fetchone()
                if product:
                    details['product_name'] = product['name']
            
            # Ако има shelf_id, добави shelf_name
            if 'shelf_id' in details:
                shelf = conn.execute(
                    "SELECT name FROM shelves WHERE id = ?", 
                    (details['shelf_id'],)
                ).fetchone()
                if shelf:
                    details['shelf_name'] = shelf['name']
            
            # Ако има from_shelf и to_shelf, добави имената им
            if 'from_shelf' in details:
                from_shelf = conn.execute(
                    "SELECT name FROM shelves WHERE id = ?", 
                    (details['from_shelf'],)
                ).fetchone()
                if from_shelf:
                    details['from_shelf_name'] = from_shelf['name']
            
            if 'to_shelf' in details:
                to_shelf = conn.execute(
                    "SELECT name FROM shelves WHERE id = ?", 
                    (details['to_shelf'],)
                ).fetchone()
                if to_shelf:
                    details['to_shelf_name'] = to_shelf['name']
            
            # Ако има user_id, добави username
            if 'user_id' in details:
                user_data = conn.execute(
                    "SELECT username FROM users WHERE id = ?", 
                    (details['user_id'],)
                ).fetchone()
                if user_data:
                    details['username'] = user_data['username']
    
    with get_db() as conn:
        conn.execute(
            "INSERT INTO audit_log (user_id, action, details) VALUES (?, ?, ?)",
            (user["id"], action, json.dumps(details) if details else None)
        )
        conn.commit()

# ---------- Pydantic Models ----------
class ScanResponse(BaseModel):
    found: bool
    product_name: str = ""
    shelf_name: str = ""
    message: str = ""

# ---------- Authentication Routes ----------
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not user or not verify_password(password, user["hashed_password"]):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid credentials"})
    # Store user in session (omit password)
    request.session["user"] = {"id": user["id"], "username": user["username"], "role": user["role"]}
    return RedirectResponse(url="/", status_code=303)

@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)

# ---------- HTML Routes (protected) ----------
@app.get("/", response_class=HTMLResponse)
async def scan_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse("index.html", {"request": request, "user": user})

@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    user = require_admin(request)
    return templates.TemplateResponse("admin.html", {"request": request, "user": user})

@app.get("/admin/shelves", response_class=HTMLResponse)
async def manage_shelves(request: Request):
    user = require_admin(request)
    with get_db() as conn:
        shelves = conn.execute("SELECT * FROM shelves ORDER BY name").fetchall()
    return templates.TemplateResponse("shelves.html", {"request": request, "shelves": shelves, "user": user})

@app.get("/admin/products", response_class=HTMLResponse)
async def manage_products(
    request: Request,
    page: int = 1,
    per_page: int = 25
):
    user = require_user(request)  # both roles can view products
    # Валидация
    page = max(1, page)
    per_page = max(1, min(100, per_page))
    offset = (page - 1) * per_page

    with get_db() as conn:
        # Общ брой продукти
        total = conn.execute("SELECT COUNT(*) as count FROM products").fetchone()["count"]
        # Продукти за текущата страница
        products = conn.execute("""
            SELECT p.*, s.name as shelf_name 
            FROM products p 
            JOIN shelves s ON p.shelf_id = s.id 
            ORDER BY p.name
            LIMIT ? OFFSET ?
        """, (per_page, offset)).fetchall()
        # Всички рафтове за падащото меню
        shelves = conn.execute("SELECT * FROM shelves ORDER BY name").fetchall()
    
    total_pages = (total + per_page - 1) // per_page if total > 0 else 1

    return templates.TemplateResponse(
        "products.html", 
        {
            "request": request, 
            "products": products, 
            "shelves": shelves, 
            "user": user,
            "page": page,
            "per_page": per_page,
            "total_products": total,
            "total_pages": total_pages
        }
    )

@app.get("/admin/users", response_class=HTMLResponse)
async def manage_users(request: Request):
    user = require_admin(request)
    with get_db() as conn:
        users = conn.execute("SELECT id, username, role, created_at FROM users ORDER BY username").fetchall()
    return templates.TemplateResponse("users.html", {"request": request, "users": users, "user": user})

@app.get("/admin/audit", response_class=HTMLResponse)
async def view_audit_log(
    request: Request, 
    page: int = 1, 
    per_page: int = 25
):
    user = require_admin(request)
    
    # Валидация на параметрите
    page = max(1, page)
    per_page = max(1, min(100, per_page))  # Ограничаваме до 100 максимум
    
    # Изчисляване на offset
    offset = (page - 1) * per_page
    
    with get_db() as conn:
        # Вземаме общия брой записи
        total = conn.execute("SELECT COUNT(*) as count FROM audit_log").fetchone()["count"]
        
        # Вземаме записите за текущата страница
        logs = conn.execute("""
            SELECT a.*, u.username 
            FROM audit_log a
            JOIN users u ON a.user_id = u.id
            ORDER BY a.timestamp DESC
            LIMIT ? OFFSET ?
        """, (per_page, offset)).fetchall()
    
    # Изчисляваме общия брой страници
    total_pages = (total + per_page - 1) // per_page
    
    return templates.TemplateResponse(
        "audit.html", 
        {
            "request": request, 
            "logs": logs, 
            "user": user,
            "page": page,
            "per_page": per_page,
            "total_logs": total,
            "total_pages": total_pages
        }
    )

# ---------- API Routes ----------
@app.post("/api/scan")
async def scan_barcode(request: Request, barcode: str = Form(...)):
    user = require_user(request)
    with get_db() as conn:
        product = conn.execute("""
            SELECT p.name AS product_name, s.name AS shelf_name
            FROM products p
            JOIN shelves s ON p.shelf_id = s.id
            WHERE p.barcode = ?
        """, (barcode.strip(),)).fetchone()
    if product:
        log_action(request, "SCAN_SUCCESS", {"barcode": barcode, "product": product["product_name"]})
        return ScanResponse(
            found=True,
            product_name=product["product_name"],
            shelf_name=product["shelf_name"]
        )
    else:
        log_action(request, "SCAN_FAIL", {"barcode": barcode})
        return ScanResponse(
            found=False,
            message=f"Product with barcode '{barcode}' not found"
        )

# ---------- Shelf CRUD (admin only) ----------
@app.post("/api/shelves")
async def add_shelf(request: Request, name: str = Form(...), description: str = Form("")):
    require_admin(request)
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO shelves (name, description) VALUES (?, ?)",
                (name.strip(), description.strip())
            )
            conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="A shelf with this name already exists")
    log_action(request, "SHELF_CREATE", {"name": name, "description": description})
    return RedirectResponse(url="/admin/shelves", status_code=303)

@app.post("/api/shelves/{shelf_id}/delete")
async def delete_shelf(request: Request, shelf_id: int):
    require_admin(request)
    with get_db() as conn:
        # Check if shelf has products
        products = conn.execute(
            "SELECT id FROM products WHERE shelf_id = ?",
            (shelf_id,)
        ).fetchall()
        if products:
            raise HTTPException(status_code=400, detail="Cannot delete shelf that has products assigned")
        conn.execute("DELETE FROM shelves WHERE id = ?", (shelf_id,))
        conn.commit()
    log_action(request, "SHELF_DELETE", {"shelf_id": shelf_id})
    return RedirectResponse(url="/admin/shelves", status_code=303)

# ---------- API Routes for JSON data ----------
@app.get("/api/shelves/json")
async def get_shelves_json(request: Request):
    """Връща списък с всички рафтове във JSON формат за AJAX заявки"""
    user = require_user(request)  # Изисква логнат потребител
    with get_db() as conn:
        shelves = conn.execute("SELECT id, name, description FROM shelves ORDER BY name").fetchall()
        # Конвертиране на sqlite3.Row обектите в речници
        shelves_list = [{"id": shelf["id"], "name": shelf["name"], "description": shelf["description"]} for shelf in shelves]
    return shelves_list

# ---------- Product CRUD (both roles) ----------
@app.post("/api/products")
async def add_product(
    request: Request,
    barcode: str = Form(...),
    name: str = Form(...),
    shelf_id: int = Form(None),  # Направете го опционален
    shelf_name: str = Form(None)  # Добавете опция за име на рафт
):
    require_user(request)
    
    # Ако е подадено име на рафт вместо ID, намерете или създайте рафта
    if shelf_name and not shelf_id:
        with get_db() as conn:
            # Провери дали рафтът съществува
            shelf = conn.execute("SELECT id FROM shelves WHERE name = ?", (shelf_name.strip(),)).fetchone()
            if shelf:
                shelf_id = shelf["id"]
            else:
                # Създай нов рафт
                cursor = conn.execute(
                    "INSERT INTO shelves (name, description) VALUES (?, ?)",
                    (shelf_name.strip(), f"Автоматично създаден при добавяне на продукт {barcode}")
                )
                conn.commit()
                shelf_id = cursor.lastrowid
    
    if not shelf_id:
        raise HTTPException(status_code=400, detail="Трябва да изберете рафт")
    
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO products (barcode, name, shelf_id) VALUES (?, ?, ?)",
                (barcode.strip(), name.strip(), shelf_id)
            )
            conn.commit()
            
            # Вземи името на рафта за отговора
            shelf = conn.execute("SELECT name FROM shelves WHERE id = ?", (shelf_id,)).fetchone()
            shelf_name = shelf["name"] if shelf else "неизвестен"
    except sqlite3.IntegrityError:
        # Провери дали заявката очаква JSON
        if request.headers.get('Accept') == 'application/json':
            raise HTTPException(status_code=400, detail="Продукт с този баркод вече съществува")
        else:
            raise HTTPException(status_code=400, detail="A product with this barcode already exists")
    
    log_action(request, "PRODUCT_CREATE", {"barcode": barcode, "name": name, "shelf_id": shelf_id})
    
    # Ако заявката очаква JSON, върни JSON отговор
    if request.headers.get('Accept') == 'application/json':
        return {
            "success": True,
            "message": "Продуктът е добавен успешно",
            "shelf_name": shelf_name
        }
    
    # Иначе пренасочи към страницата с продукти
    return RedirectResponse(url="/admin/products", status_code=303)

@app.post("/api/products/{product_id}/delete")
async def delete_product(request: Request, product_id: int):
    require_user(request)
    with get_db() as conn:
        product = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        conn.commit()
    log_action(request, "PRODUCT_DELETE", {"product_id": product_id, "barcode": product["barcode"], "name": product["name"]})
    return RedirectResponse(url="/admin/products", status_code=303)

@app.post("/api/products/{product_id}/move")
async def move_product(request: Request, product_id: int, new_shelf_id: int = Form(...)):
    user = require_user(request)
    with get_db() as conn:
        product = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        shelf = conn.execute("SELECT id FROM shelves WHERE id = ?", (new_shelf_id,)).fetchone()
        if not shelf:
            raise HTTPException(status_code=404, detail="Shelf not found")
        conn.execute("UPDATE products SET shelf_id = ? WHERE id = ?", (new_shelf_id, product_id))
        conn.commit()
    log_action(request, "PRODUCT_MOVE", {"product_id": product_id, "from_shelf": product["shelf_id"], "to_shelf": new_shelf_id})
    return RedirectResponse(url="/admin/products", status_code=303)

# ---------- User Management (admin only) ----------
@app.post("/api/users")
async def add_user(request: Request, username: str = Form(...), password: str = Form(...), role: str = Form(...)):
    require_admin(request)
    hashed = get_password_hash(password)
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
                (username.strip(), hashed, role)
            )
            conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Username already exists")
    log_action(request, "USER_CREATE", {"username": username, "role": role})
    return RedirectResponse(url="/admin/users", status_code=303)

@app.post("/api/users/{user_id}/delete")
async def delete_user(request: Request, user_id: int):
    admin = require_admin(request)
    
    # Проверка дали потребителят се опитва да изтрие себе си
    if admin["id"] == user_id:
        raise HTTPException(status_code=400, detail="Не можете да изтриете собствения си профил")
    
    with get_db() as conn:
        # Проверка дали потребителят е admin по име
        user = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="Потребителят не е намерен")
        
        # Забрана за изтриване на потребител с име 'admin'
        if user["username"] == "admin":
            raise HTTPException(status_code=400, detail="Администратор 'admin' не може да бъде изтрит")
        
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    
    log_action(request, "USER_DELETE", {"user_id": user_id, "username": user["username"]})
    return RedirectResponse(url="/admin/users", status_code=303)

@app.post("/api/users/{user_id}/password")
async def change_password(request: Request, user_id: int, new_password: str = Form(...)):
    user = require_user(request)
    if user["role"] != "admin" and user["id"] != user_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    hashed = get_password_hash(new_password)
    with get_db() as conn:
        conn.execute("UPDATE users SET hashed_password = ? WHERE id = ?", (hashed, user_id))
        conn.commit()
    log_action(request, "PASSWORD_CHANGE", {"user_id": user_id})
    return RedirectResponse(url="/admin/users" if user["role"] == "admin" else "/", status_code=303)

# ---------- Reporting ----------
@app.get("/api/report/shelves")
async def download_shelf_report(request: Request):
    user = require_user(request)
    with get_db() as conn:
        data = conn.execute("""
            SELECT s.id as shelf_id, s.name as shelf_name, s.description,
                   p.id as product_id, p.barcode, p.name as product_name
            FROM shelves s
            LEFT JOIN products p ON s.id = p.shelf_id
            ORDER BY s.name, p.name
        """).fetchall()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Shelf ID", "Shelf Name", "Shelf Description", "Product ID", "Barcode", "Product Name"])
    for row in data:
        writer.writerow([row["shelf_id"], row["shelf_name"], row["description"],
                         row["product_id"] or "", row["barcode"] or "", row["product_name"] or ""])
    response = Response(content=output.getvalue(), media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=shelf_report.csv"
    log_action(request, "REPORT_DOWNLOAD", {"report": "shelves"})
    return response

# ---------- Health Check ----------
@app.get("/api/health")
async def health_check():
    return {"status": "healthy", "database": "connected"}

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=5000, reload=False)