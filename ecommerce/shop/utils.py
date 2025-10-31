# shop/utils.py
from .models import Cart
from django.db import transaction

def get_or_create_cart_for_request(request):
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user, session_id=None)
        return cart
    # ensure session exists
    if not request.session.session_key:
        request.session.save()
    cart, _ = Cart.objects.get_or_create(user=None, session_id=request.session.session_key)
    return cart
