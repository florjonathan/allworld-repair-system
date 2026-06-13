from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import case
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import date, datetime, timedelta
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-secret-key')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///allworld_repair.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

class Branch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    address = db.Column(db.String(255), default='')

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(60), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), nullable=False, default='technician') # admin, manager, frontdesk, technician
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=True)
    branch = db.relationship('Branch')

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(50), default='')
    email = db.Column(db.String(120), default='')
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False)
    branch = db.relationship('Branch')

class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)
    device_name = db.Column(db.String(120), nullable=False)
    imei_serial = db.Column(db.String(120), default='')
    customer = db.relationship('Customer')

class Repair(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    repair_no = db.Column(db.String(30), unique=True, nullable=False)
    date_received = db.Column(db.Date, nullable=False, default=date.today)
    due_date = db.Column(db.Date, nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'), nullable=False)
    technician_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False)
    problem = db.Column(db.String(255), nullable=False)
    diagnosis = db.Column(db.Text, default='')
    repair_notes = db.Column(db.Text, default='')
    status = db.Column(db.String(30), default='In Progress')
    cost = db.Column(db.Float, default=0)
    price = db.Column(db.Float, default=0)
    customer = db.relationship('Customer')
    device = db.relationship('Device')
    technician = db.relationship('User')
    branch = db.relationship('Branch')

class CustomerOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_no = db.Column(db.String(30), unique=True, nullable=False)
    order_date = db.Column(db.Date, nullable=False, default=date.today)
    expected_date = db.Column(db.Date, nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False)
    repair_id = db.Column(db.Integer, db.ForeignKey('repair.id'), nullable=True)
    order_type = db.Column(db.String(30), nullable=False, default='Part')
    item_name = db.Column(db.String(150), nullable=False)
    brand_model = db.Column(db.String(150), default='')
    quantity = db.Column(db.Integer, default=1)
    supplier = db.Column(db.String(120), default='')
    status = db.Column(db.String(40), default='Ordered')
    notes = db.Column(db.Text, default='')
    price = db.Column(db.Float, default=0)
    down_payment = db.Column(db.Float, default=0)
    customer = db.relationship('Customer')
    branch = db.relationship('Branch')
    repair = db.relationship('Repair')


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        # If the saved session points to a deleted/missing user, reset it and go back to login.
        if current_user() is None:
            session.clear()
            flash('Please login again.', 'warning')
            return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapper

def current_user():
    return User.query.get(session.get('user_id')) if session.get('user_id') else None

def has_role(*roles):
    me = current_user()
    return bool(me and me.role in roles)

def role_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if 'user_id' not in session:
                return redirect(url_for('login'))
            if not has_role(*roles):
                flash('You do not have permission to access that page.', 'danger')
                return redirect(url_for('dashboard'))
            return fn(*args, **kwargs)
        return wrapper
    return deco

def can_access_management():
    return has_role('admin','manager')

def can_create_repair():
    return has_role('admin','manager','frontdesk')

def can_access_orders():
    return has_role('admin','manager','frontdesk')

def can_edit_customer():
    return has_role('admin','manager','frontdesk')

def can_delete_customer():
    return has_role('admin')

def notification_summary():
    me = current_user()
    empty = {'total': 0, 'ready_pickup': 0, 'overdue_repairs': 0, 'arrived_orders': 0, 'pending_orders': 0}
    if not me:
        return empty
    repairs_q = scoped_repairs_query()
    orders_q = scoped_orders_query()
    overdue_q = repairs_q.filter(Repair.due_date != None, Repair.due_date < date.today()).filter(~Repair.status.in_(['Completed', 'Released', 'Cancelled', 'Claimed']))
    ready_pickup = repairs_q.filter_by(status='For Pick Up').count()
    overdue_repairs = overdue_q.count()
    arrived_orders = orders_q.filter_by(status='Arrived').count() if me.role != 'technician' else 0
    pending_orders = orders_q.filter(CustomerOrder.status.in_(['Ordered', 'Waiting Supplier'])).count() if me.role != 'technician' else 0
    total = ready_pickup + overdue_repairs + arrived_orders + pending_orders
    return {
        'total': total,
        'ready_pickup': ready_pickup,
        'overdue_repairs': overdue_repairs,
        'arrived_orders': arrived_orders,
        'pending_orders': pending_orders
    }

@app.context_processor
def inject_user():
    return {
        'me': current_user(),
        'today': date.today(),
        'notifications': notification_summary(),
        'can_access_management': can_access_management,
        'can_create_repair': can_create_repair,
        'can_access_orders': can_access_orders,
        'can_edit_customer': can_edit_customer,
        'can_delete_customer': can_delete_customer
    }

def scoped_repairs_query():
    me = current_user()
    q = Repair.query
    if not me:
        return q.filter(False)
    if me.role == 'admin':
        return q
    q = q.filter_by(branch_id=me.branch_id)
    if me.role == 'technician':
        q = q.filter(Repair.technician_id == me.id)
        q = q.filter(~Repair.status.in_(['Completed', 'Released', 'Cancelled', 'Claimed']))
    return q

def scoped_orders_query():
    me = current_user()
    q = CustomerOrder.query
    if not me or me.role == 'technician':
        return q.filter(False)
    if me.role != 'admin':
        q = q.filter_by(branch_id=me.branch_id)
    return q


def repair_queue_order():
    """Active customer entries first, oldest to latest.
    Completed/Released/Cancelled/Claimed repairs are pushed to the bottom so
    the team can prioritize customers that still need action."""
    completed_statuses = ['Completed', 'Released', 'Cancelled', 'Claimed']
    queue_rank = case((Repair.status.in_(completed_statuses), 1), else_=0)
    return (queue_rank.asc(), Repair.date_received.asc(), Repair.id.asc())

def scoped_branch_id():
    me = current_user()
    if me.role == 'admin':
        return request.args.get('branch_id', type=int) or request.form.get('branch_id', type=int)
    return me.branch_id

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password_hash, request.form['password']):
            session['user_id'] = user.id
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required
def dashboard():
    me = current_user()
    branch_id = request.args.get('branch_id', type=int)
    q = scoped_repairs_query()
    if branch_id and me.role == 'admin':
        q = q.filter_by(branch_id=branch_id)
    repairs = q.order_by(*repair_queue_order()).limit(8).all()
    base = q
    stats = {
        'total_repairs': base.count(),
        'in_progress': base.filter_by(status='In Progress').count(),
        'completed': base.filter_by(status='Completed').count(),
        'pickup': base.filter_by(status='For Pick Up').count(),
        'customers': Customer.query.count() if me.role == 'admin' else Customer.query.filter_by(branch_id=me.branch_id).count(),
        'devices': Device.query.count() if me.role == 'admin' else Device.query.join(Customer).filter(Customer.branch_id==me.branch_id).count(),
        'technicians': User.query.filter_by(role='technician').count(),
        'users': User.query.count()
    }
    return render_template('dashboard.html', repairs=repairs, stats=stats, branches=Branch.query.all(), selected_branch=branch_id)

@app.route('/repairs')
@login_required
def repairs():
    base_q = scoped_repairs_query()
    counts = {
        'all': base_q.count(),
        'in_progress': base_q.filter_by(status='In Progress').count(),
        'pickup': base_q.filter_by(status='For Pick Up').count(),
        'completed': base_q.filter_by(status='Completed').count(),
        'cancelled': base_q.filter_by(status='Cancelled').count(),
    }
    q = scoped_repairs_query()
    search = request.args.get('q','').strip()
    status = request.args.get('status','')
    technician_id = request.args.get('technician_id', type=int)
    priority = request.args.get('priority','')
    date_range = request.args.get('date_range','')
    if search:
        q = q.join(Customer).join(Device).filter(db.or_(Customer.name.contains(search), Device.device_name.contains(search), Device.imei_serial.contains(search), Repair.repair_no.contains(search), Repair.problem.contains(search)))
    if status:
        q = q.filter(Repair.status == status)
    if technician_id:
        q = q.filter(Repair.technician_id == technician_id)
    technicians = User.query.filter_by(role='technician').all() if current_user().role == 'admin' else User.query.filter_by(role='technician', branch_id=current_user().branch_id).all()
    return render_template('repairs.html', repairs=q.order_by(*repair_queue_order()).all(), search=search, status=status, technicians=technicians, technician_id=technician_id, priority=priority, date_range=date_range, counts=counts)

@app.route('/repairs/new', methods=['GET','POST'])
@login_required
def new_repair():
    if not can_create_repair():
        flash('Only admin, manager, or frontdesk can create new repairs.', 'danger')
        return redirect(url_for('repairs'))
    me = current_user()
    if request.method == 'POST':
        branch_id = scoped_branch_id()
        if not branch_id:
            flash('Please select a branch.', 'danger'); return redirect(url_for('new_repair'))
        customer = Customer(name=request.form['customer_name'], phone=request.form.get('phone',''), email=request.form.get('email',''), branch_id=branch_id)
        db.session.add(customer); db.session.flush()
        device = Device(customer_id=customer.id, device_name=request.form['device_name'], imei_serial=request.form.get('imei_serial',''))
        db.session.add(device); db.session.flush()
        next_no = Repair.query.count()+1
        repair_no = f"AR-{date.today().year}-{next_no:05d}"
        repair = Repair(repair_no=repair_no, date_received=datetime.strptime(request.form['date_received'], '%Y-%m-%d').date(),
                        due_date=datetime.strptime(request.form['due_date'], '%Y-%m-%d').date() if request.form.get('due_date') else None,
                        customer_id=customer.id, device_id=device.id, technician_id=request.form.get('technician_id') or None,
                        branch_id=branch_id, problem=request.form['problem'], diagnosis=request.form.get('diagnosis',''),
                        status=request.form.get('status','In Progress'), cost=float(request.form.get('cost') or 0), price=float(request.form.get('price') or 0))
        db.session.add(repair); db.session.commit()
        if request.form.get('action') == 'create_print':
            flash('Repair booking created. Print preview is ready.', 'success')
            return redirect(url_for('print_jo', repair_id=repair.id))
        flash('Repair booking created.', 'success')
        return redirect(url_for('repairs'))
    branches = Branch.query.all()
    technicians = User.query.filter_by(role='technician').all() if me.role == 'admin' else User.query.filter_by(role='technician', branch_id=me.branch_id).all()
    
    next_no = Repair.query.count() + 1
    next_repair_no = f"AR-{date.today().year}-{next_no:05d}"
    return render_template('repair_form.html', repair=None, branches=branches, technicians=technicians, next_repair_no=next_repair_no)

@app.route('/repairs/<int:repair_id>/edit', methods=['GET','POST'])
@login_required
def edit_repair(repair_id):
    repair = scoped_repairs_query().filter_by(id=repair_id).first_or_404()
    if request.method == 'POST':
        me = current_user()
        if me.role == 'technician':
            # Technician can only update repair status, findings and remarks.
            repair.status = request.form.get('status', repair.status)
            repair.diagnosis = request.form.get('diagnosis', repair.diagnosis)
            repair.repair_notes = request.form.get('repair_notes', repair.repair_notes)
        else:
            repair.customer.name = request.form['customer_name']; repair.customer.phone = request.form.get('phone',''); repair.customer.email = request.form.get('email','')
            repair.device.device_name = request.form['device_name']; repair.device.imei_serial = request.form.get('imei_serial','')
            repair.problem = request.form['problem']; repair.diagnosis = request.form.get('diagnosis',''); repair.repair_notes = request.form.get('repair_notes','')
            repair.status = request.form.get('status','In Progress'); repair.technician_id = request.form.get('technician_id') or None
            repair.cost = float(request.form.get('cost') or 0); repair.price = float(request.form.get('price') or 0)
            repair.date_received = datetime.strptime(request.form['date_received'], '%Y-%m-%d').date() if request.form.get('date_received') else repair.date_received
            repair.due_date = datetime.strptime(request.form['due_date'], '%Y-%m-%d').date() if request.form.get('due_date') else None
        db.session.commit(); flash('Repair updated.', 'success')
        return redirect(url_for('repairs'))
    technicians = User.query.filter_by(role='technician').all() if current_user().role=='admin' else User.query.filter_by(role='technician', branch_id=current_user().branch_id).all()
    return render_template('repair_form.html', repair=repair, branches=Branch.query.all(), technicians=technicians)


@app.route('/repairs/<int:repair_id>/print')
@login_required
def print_jo(repair_id):
    repair = scoped_repairs_query().filter_by(id=repair_id).first_or_404()
    return render_template('print_jo.html', repair=repair)


@app.route('/orders')
@login_required
def orders():
    if not can_access_orders():
        flash('Customer Orders are not available for technician accounts.', 'danger')
        return redirect(url_for('dashboard'))
    q = scoped_orders_query()
    search = request.args.get('q','').strip()
    status = request.args.get('status','')
    order_type = request.args.get('order_type','')
    if search:
        q = q.join(Customer).filter(db.or_(Customer.name.contains(search), Customer.phone.contains(search), CustomerOrder.order_no.contains(search), CustomerOrder.item_name.contains(search), CustomerOrder.brand_model.contains(search)))
    if status:
        q = q.filter(CustomerOrder.status == status)
    if order_type:
        q = q.filter(CustomerOrder.order_type == order_type)
    counts_base = scoped_orders_query()
    counts = {
        'all': counts_base.count(),
        'ordered': counts_base.filter_by(status='Ordered').count(),
        'supplier': counts_base.filter_by(status='Waiting Supplier').count(),
        'arrived': counts_base.filter_by(status='Arrived').count(),
        'claimed': counts_base.filter_by(status='Claimed').count(),
    }
    return render_template('orders.html', orders=q.order_by(CustomerOrder.id.desc()).all(), search=search, status=status, order_type=order_type, counts=counts)

@app.route('/orders/new', methods=['GET','POST'])
@login_required
def new_order():
    if not can_access_orders():
        flash('You do not have permission to create customer orders.', 'danger')
        return redirect(url_for('dashboard'))
    me = current_user()
    repair = None
    repair_id = request.args.get('repair_id', type=int)
    if repair_id:
        repair = scoped_repairs_query().filter_by(id=repair_id).first()
    if request.method == 'POST':
        branch_id = scoped_branch_id()
        if not branch_id:
            flash('Please select a branch.', 'danger')
            return redirect(url_for('new_order'))
        customer = Customer(name=request.form['customer_name'], phone=request.form.get('phone',''), email=request.form.get('email',''), branch_id=branch_id)
        db.session.add(customer); db.session.flush()
        next_no = CustomerOrder.query.count()+1
        order_no = f"PO-{date.today().year}-{next_no:05d}"
        order = CustomerOrder(
            order_no=order_no,
            order_date=datetime.strptime(request.form['order_date'], '%Y-%m-%d').date() if request.form.get('order_date') else date.today(),
            expected_date=datetime.strptime(request.form['expected_date'], '%Y-%m-%d').date() if request.form.get('expected_date') else None,
            customer_id=customer.id,
            branch_id=branch_id,
            repair_id=request.form.get('repair_id') or None,
            order_type=request.form.get('order_type','Part'),
            item_name=request.form['item_name'],
            brand_model=request.form.get('brand_model',''),
            quantity=int(request.form.get('quantity') or 1),
            supplier=request.form.get('supplier',''),
            status=request.form.get('status','Ordered'),
            notes=request.form.get('notes',''),
            price=float(request.form.get('price') or 0),
            down_payment=float(request.form.get('down_payment') or 0)
        )
        db.session.add(order); db.session.commit()
        if request.form.get('action') == 'create_print':
            flash('Customer order created. Print preview is ready.', 'success')
            return redirect(url_for('print_po', order_id=order.id))
        flash('Customer order created.', 'success')
        return redirect(url_for('orders'))
    branches = Branch.query.all()
    next_no = CustomerOrder.query.count() + 1
    next_order_no = f"PO-{date.today().year}-{next_no:05d}"
    return render_template('order_form.html', order=None, branches=branches, next_order_no=next_order_no, repair=repair)


@app.route('/orders/<int:order_id>/print')
@login_required
def print_po(order_id):
    if not can_access_orders():
        flash('You do not have permission to print customer orders.', 'danger')
        return redirect(url_for('dashboard'))
    order = scoped_orders_query().filter_by(id=order_id).first_or_404()
    return render_template('print_po.html', order=order)

@app.route('/orders/<int:order_id>/edit', methods=['GET','POST'])
@login_required
def edit_order(order_id):
    if not can_access_orders():
        flash('You do not have permission to edit customer orders.', 'danger')
        return redirect(url_for('dashboard'))
    order = scoped_orders_query().filter_by(id=order_id).first_or_404()
    if request.method == 'POST':
        order.customer.name = request.form['customer_name']
        order.customer.phone = request.form.get('phone','')
        order.customer.email = request.form.get('email','')
        order.order_date = datetime.strptime(request.form['order_date'], '%Y-%m-%d').date() if request.form.get('order_date') else order.order_date
        order.expected_date = datetime.strptime(request.form['expected_date'], '%Y-%m-%d').date() if request.form.get('expected_date') else None
        order.order_type = request.form.get('order_type','Part')
        order.item_name = request.form['item_name']
        order.brand_model = request.form.get('brand_model','')
        order.quantity = int(request.form.get('quantity') or 1)
        order.supplier = request.form.get('supplier','')
        order.status = request.form.get('status','Ordered')
        order.notes = request.form.get('notes','')
        order.price = float(request.form.get('price') or 0)
        order.down_payment = float(request.form.get('down_payment') or 0)
        db.session.commit()
        flash('Customer order updated.', 'success')
        return redirect(url_for('orders'))
    return render_template('order_form.html', order=order, branches=Branch.query.all(), next_order_no=None, repair=order.repair)

@app.route('/customers')
@login_required
def customers():
    if current_user().role == 'technician':
        flash('Customer list is not available for technician accounts.', 'danger')
        return redirect(url_for('dashboard'))
    q = Customer.query if current_user().role == 'admin' else Customer.query.filter_by(branch_id=current_user().branch_id)
    return render_template('customers.html', customers=q.order_by(Customer.name).all())

@app.route('/customers/<int:customer_id>/edit', methods=['GET','POST'])
@login_required
def edit_customer(customer_id):
    if not can_edit_customer():
        flash('You do not have permission to edit customers.', 'danger')
        return redirect(url_for('customers'))
    q = Customer.query if current_user().role == 'admin' else Customer.query.filter_by(branch_id=current_user().branch_id)
    customer = q.filter_by(id=customer_id).first_or_404()
    if request.method == 'POST':
        customer.name = request.form['name']
        customer.phone = request.form.get('phone','')
        customer.email = request.form.get('email','')
        if current_user().role == 'admin' and request.form.get('branch_id'):
            customer.branch_id = int(request.form.get('branch_id'))
        db.session.commit()
        flash('Customer updated.', 'success')
        return redirect(url_for('customers'))
    return render_template('customer_form.html', customer=customer, branches=Branch.query.all())

@app.route('/customers/<int:customer_id>/delete', methods=['POST'])
@login_required
def delete_customer(customer_id):
    if not can_delete_customer():
        flash('Admin access only for deleting customers.', 'danger')
        return redirect(url_for('customers'))
    customer = Customer.query.get_or_404(customer_id)

    # Admin delete removes the complete customer record including related devices, repairs and customer orders.
    # This keeps the Customer List clean when an admin intentionally deletes a record.
    CustomerOrder.query.filter_by(customer_id=customer.id).delete()
    Repair.query.filter_by(customer_id=customer.id).delete()
    Device.query.filter_by(customer_id=customer.id).delete()
    db.session.delete(customer)
    db.session.commit()
    flash('Customer and related records deleted.', 'success')
    return redirect(url_for('customers'))

@app.route('/users', methods=['GET','POST'])
@login_required
def users():
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger'); return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        if User.query.filter_by(username=username).first():
            flash('Username already exists.', 'danger')
            return redirect(url_for('users'))
        user = User(name=request.form['name'], username=username, password_hash=generate_password_hash(request.form['password']), role=request.form['role'], branch_id=request.form.get('branch_id') or None)
        db.session.add(user); db.session.commit(); flash('User account created.', 'success')
        return redirect(url_for('users'))
    return render_template('users.html', users=User.query.order_by(User.role, User.name).all(), branches=Branch.query.all())

@app.route('/users/<int:user_id>/edit', methods=['GET','POST'])
@login_required
def edit_user(user_id):
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger')
        return redirect(url_for('dashboard'))
    user = User.query.get_or_404(user_id)
    if request.method == 'POST':
        username = request.form['username'].strip()
        existing = User.query.filter_by(username=username).first()
        if existing and existing.id != user.id:
            flash('Username already exists.', 'danger')
            return redirect(url_for('edit_user', user_id=user.id))
        user.name = request.form['name']
        user.username = username
        user.role = request.form['role']
        user.branch_id = request.form.get('branch_id') or None
        if request.form.get('password'):
            user.password_hash = generate_password_hash(request.form['password'])
        db.session.commit()
        flash('User account updated.', 'success')
        return redirect(url_for('users'))
    return render_template('user_form.html', user=user, branches=Branch.query.all())

@app.route('/users/<int:user_id>/delete', methods=['POST'])
@login_required
def delete_user(user_id):
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger')
        return redirect(url_for('dashboard'))
    if user_id == current_user().id:
        flash('You cannot delete your own logged-in account.', 'danger')
        return redirect(url_for('users'))
    user = User.query.get_or_404(user_id)
    # Keep old repair records but unassign technician if the account is removed.
    Repair.query.filter_by(technician_id=user.id).update({'technician_id': None})
    db.session.delete(user)
    db.session.commit()
    flash('User account deleted.', 'success')
    return redirect(url_for('users'))

@app.route('/branches', methods=['GET','POST'])
@login_required
def branches():
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        name = request.form['name'].strip()
        address = request.form.get('address','').strip()
        if Branch.query.filter(Branch.name == name).first():
            flash('Branch name already exists.', 'danger')
            return redirect(url_for('branches'))
        db.session.add(Branch(name=name, address=address))
        db.session.commit()
        flash('Branch added.', 'success')
        return redirect(url_for('branches'))
    return render_template('branches.html', branches=Branch.query.order_by(Branch.name).all())

@app.route('/branches/<int:branch_id>/edit', methods=['POST'])
@login_required
def edit_branch(branch_id):
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger')
        return redirect(url_for('dashboard'))
    branch = Branch.query.get_or_404(branch_id)
    name = request.form['name'].strip()
    address = request.form.get('address','').strip()
    existing = Branch.query.filter(Branch.name == name, Branch.id != branch.id).first()
    if existing:
        flash('Branch name already exists.', 'danger')
        return redirect(url_for('branches'))
    branch.name = name
    branch.address = address
    db.session.commit()
    flash('Branch updated.', 'success')
    return redirect(url_for('branches'))

@app.route('/branches/<int:branch_id>/delete', methods=['POST'])
@login_required
def delete_branch(branch_id):
    if current_user().role != 'admin':
        flash('Admin access only.', 'danger')
        return redirect(url_for('dashboard'))
    branch = Branch.query.get_or_404(branch_id)
    if Branch.query.count() <= 1:
        flash('You cannot delete the last branch.', 'danger')
        return redirect(url_for('branches'))

    # Full admin delete: remove branch-related operational data and unassign/remove branch users.
    # Admin users are preserved and set to all-branch access.
    customers = Customer.query.filter_by(branch_id=branch.id).all()
    customer_ids = [c.id for c in customers]
    if customer_ids:
        Repair.query.filter(Repair.customer_id.in_(customer_ids)).delete(synchronize_session=False)
        CustomerOrder.query.filter(CustomerOrder.customer_id.in_(customer_ids)).delete(synchronize_session=False)
        Device.query.filter(Device.customer_id.in_(customer_ids)).delete(synchronize_session=False)
        Customer.query.filter(Customer.id.in_(customer_ids)).delete(synchronize_session=False)
    Repair.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
    CustomerOrder.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
    for user in User.query.filter_by(branch_id=branch.id).all():
        if user.role == 'admin':
            user.branch_id = None
        else:
            db.session.delete(user)
    db.session.delete(branch)
    db.session.commit()
    flash('Branch and related records deleted.', 'success')
    return redirect(url_for('branches'))

def report_date_range(period, custom_from=None, custom_to=None):
    today = date.today()
    if period == 'day':
        return today, today
    if period == 'week':
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    if period == 'year':
        return date(today.year, 1, 1), date(today.year, 12, 31)
    if period == 'custom':
        start = datetime.strptime(custom_from, '%Y-%m-%d').date() if custom_from else today
        end = datetime.strptime(custom_to, '%Y-%m-%d').date() if custom_to else today
        return start, end
    # default monthly report
    start = date(today.year, today.month, 1)
    next_month = date(today.year + (today.month == 12), 1 if today.month == 12 else today.month + 1, 1)
    return start, next_month - timedelta(days=1)

@app.route('/reports')
@login_required
def reports():
    if not has_role('admin','manager'):
        flash('Reports are available for admin and manager accounts only.', 'danger')
        return redirect(url_for('dashboard'))

    period = request.args.get('period', 'month')
    branch_id = request.args.get('branch_id', type=int)
    start, end = report_date_range(period, request.args.get('date_from'), request.args.get('date_to'))

    repairs_q = scoped_repairs_query().filter(Repair.date_received >= start, Repair.date_received <= end)
    orders_q = scoped_orders_query().filter(CustomerOrder.order_date >= start, CustomerOrder.order_date <= end)

    if current_user().role == 'admin' and branch_id:
        repairs_q = repairs_q.filter(Repair.branch_id == branch_id)
        orders_q = orders_q.filter(CustomerOrder.branch_id == branch_id)

    repairs = repairs_q.order_by(Repair.date_received.desc()).all()
    orders = orders_q.order_by(CustomerOrder.order_date.desc()).all()

    repair_sales = sum((r.price or 0) for r in repairs)
    repair_cost = sum((r.cost or 0) for r in repairs)
    order_sales = sum((o.price or 0) for o in orders)
    total_sales = repair_sales + order_sales
    total_cost = repair_cost
    profit = total_sales - total_cost

    completed = [r for r in repairs if r.status in ['Completed', 'Released', 'Claimed']]
    pickup = [r for r in repairs if r.status == 'For Pick Up']
    in_progress = [r for r in repairs if r.status not in ['Completed', 'Released', 'Claimed', 'Cancelled']]

    technician_stats = []
    techs = User.query.filter_by(role='technician').all()
    for t in techs:
        tech_repairs = [r for r in repairs if r.technician_id == t.id]
        if tech_repairs:
            technician_stats.append({
                'name': t.name,
                'branch': t.branch.name if t.branch else '-',
                'total': len(tech_repairs),
                'completed': len([r for r in tech_repairs if r.status in ['Completed','Released','Claimed']]),
                'pickup': len([r for r in tech_repairs if r.status == 'For Pick Up']),
                'sales': sum((r.price or 0) for r in tech_repairs)
            })
    technician_stats.sort(key=lambda x: (x['completed'], x['total'], x['sales']), reverse=True)

    branch_stats = []
    visible_branches = Branch.query.all() if current_user().role == 'admin' else [current_user().branch]
    for b in visible_branches:
        if not b:
            continue
        brepairs = [r for r in repairs if r.branch_id == b.id]
        borders = [o for o in orders if o.branch_id == b.id]
        branch_stats.append({
            'name': b.name,
            'repairs': len(brepairs),
            'completed': len([r for r in brepairs if r.status in ['Completed','Released','Claimed']]),
            'orders': len(borders),
            'sales': sum((r.price or 0) for r in brepairs) + sum((o.price or 0) for o in borders)
        })
    branch_stats.sort(key=lambda x: x['sales'], reverse=True)

    return render_template(
        'reports.html',
        period=period, start=start, end=end, selected_branch_id=branch_id, branches=Branch.query.all(),
        total_sales=total_sales, repair_sales=repair_sales, order_sales=order_sales, total_cost=total_cost, profit=profit,
        repairs=repairs, orders=orders, completed_count=len(completed), pickup_count=len(pickup), in_progress_count=len(in_progress),
        technician_stats=technician_stats, branch_stats=branch_stats
    )


def ensure_default_accounts():
    # Adds missing demo roles to older databases without removing existing data.
    main = Branch.query.first()
    if not main:
        return
    demo_users = [
        ('Admin User', 'admin', 'admin123', 'admin', None),
        ('Branch Manager', 'manager', 'manager123', 'manager', main.id),
        ('Frontdesk Staff', 'frontdesk', 'frontdesk123', 'frontdesk', main.id),
        ('Jonathan Flor', 'jonathan', 'tech123', 'technician', main.id),
    ]
    changed = False
    for name, username, password, role, branch_id in demo_users:
        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(name=name, username=username, password_hash=generate_password_hash(password), role=role, branch_id=branch_id)
            db.session.add(user); changed = True
        else:
            if user.role != role:
                user.role = role; changed = True
            if role != 'admin' and not user.branch_id:
                user.branch_id = branch_id; changed = True
    if changed:
        db.session.commit()

def seed():
    if Branch.query.count():
        ensure_default_accounts()
        return
    main = Branch(name='Main Branch', address='Allworld Communications')
    cebu = Branch(name='Cebu Branch', address='Cebu City')
    db.session.add_all([main, cebu]); db.session.flush()
    admin = User(name='Admin User', username='admin', password_hash=generate_password_hash('admin123'), role='admin')
    manager = User(name='Branch Manager', username='manager', password_hash=generate_password_hash('manager123'), role='manager', branch_id=main.id)
    frontdesk = User(name='Frontdesk Staff', username='frontdesk', password_hash=generate_password_hash('frontdesk123'), role='frontdesk', branch_id=main.id)
    jon = User(name='Jonathan Flor', username='jonathan', password_hash=generate_password_hash('tech123'), role='technician', branch_id=main.id)
    jer = User(name='Jerome Daz', username='jerome', password_hash=generate_password_hash('tech123'), role='technician', branch_id=main.id)
    db.session.add_all([admin, manager, frontdesk, jon, jer]); db.session.flush()
    samples = [('Juan Dela Cruz','iPhone 13','Battery Drain','In Progress', jon.id),('Maria Santos','Samsung S23','Screen Cracked','For Pick Up', jer.id),('Ana Garcia','Canon G2010','Paper Jam','Completed', jon.id)]
    for i, s in enumerate(samples, start=1):
        cust=Customer(name=s[0], phone='09xx-xxx-xxxx', branch_id=main.id); db.session.add(cust); db.session.flush()
        dev=Device(customer_id=cust.id, device_name=s[1], imei_serial=f'SN{i:05d}'); db.session.add(dev); db.session.flush()
        db.session.add(Repair(repair_no=f'AR-2024-{i:05d}', date_received=date.today()-timedelta(days=i), due_date=date.today()+timedelta(days=3), customer_id=cust.id, device_id=dev.id, technician_id=s[4], branch_id=main.id, problem=s[2], status=s[3], cost=500, price=1200))
    # Sample customer order
    cust=Customer(name='Alec Domalaon', phone='0917 153 2097', email='alecdomalaon@gmail.com', branch_id=main.id); db.session.add(cust); db.session.flush()
    db.session.add(CustomerOrder(order_no=f'PO-{date.today().year}-00001', order_date=date.today(), expected_date=date.today()+timedelta(days=7), customer_id=cust.id, branch_id=main.id, order_type='Part', item_name='iPhone 13 Battery', brand_model='Apple iPhone 13', quantity=1, supplier='Local Supplier', status='Ordered', price=2500, down_payment=500, notes='Customer requested replacement battery.'))
    db.session.commit()

if __name__ == '__main__':
    with app.app_context():
        db.create_all(); seed()
    app.run(debug=True)
