# shop/views.py
from django.db import transaction
from django.db.models import F
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Product, CartItem, Order, OrderItem
from .serializers import (
    ProductSerializer, CartSerializer, AddToCartSerializer,
    UpdateCartItemSerializer, OrderSerializer, CheckoutSerializer
)
from .utils import get_or_create_cart_for_request

class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all().order_by('-created_at')
    serializer_class = ProductSerializer

class CartViewSet(viewsets.ViewSet):
    """
    list: Get current cart (items + totals)
    add: Add product to cart
    update_item: Change quantity (0 deletes)
    remove_item: Remove a product from cart
    checkout: Convert cart -> order atomically
    """

    def list(self, request):
        cart = get_or_create_cart_for_request(request)
        from .serializers import CartSerializer
        return Response(CartSerializer(cart).data, status=200)

    @action(detail=False, methods=['post'])
    def add(self, request):
        cart = get_or_create_cart_for_request(request)
        ser = AddToCartSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        product_id = ser.validated_data['product_id']
        qty = ser.validated_data['quantity']

        with transaction.atomic():
            try:
                product = Product.objects.get(pk=product_id, is_active=True)
            except Product.DoesNotExist:
                return Response({'detail': 'Product not found'}, status=404)
            if product.stock < qty:
                return Response({'detail': 'Insufficient stock'}, status=400)

            item, created = CartItem.objects.select_for_update().get_or_create(
                cart=cart, product=product,
                defaults={'quantity': qty, 'price_snapshot': product.price}
            )
            if not created:
                new_qty = item.quantity + qty
                if product.stock < new_qty:
                    return Response({'detail': 'Insufficient stock'}, status=400)
                item.quantity = new_qty
                item.price_snapshot = product.price
                item.save()

        from .serializers import CartSerializer
        return Response(CartSerializer(cart).data, status=200)

    @action(detail=False, methods=['patch'], url_path='item/(?P<item_id>[^/.]+)')
    def update_item(self, request, item_id=None):
        cart = get_or_create_cart_for_request(request)
        ser = UpdateCartItemSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        qty = ser.validated_data['quantity']

        with transaction.atomic():
            try:
                item = CartItem.objects.select_for_update().get(pk=item_id, cart=cart)
            except CartItem.DoesNotExist:
                return Response({'detail': 'Item not found'}, status=404)
            if qty == 0:
                item.delete()
            else:
                if item.product.stock < qty:
                    return Response({'detail': 'Insufficient stock'}, status=400)
                item.quantity = qty
                item.price_snapshot = item.product.price
                item.save()

        from .serializers import CartSerializer
        return Response(CartSerializer(cart).data, status=200)

    @action(detail=False, methods=['delete'], url_path='item/(?P<item_id>[^/.]+)')
    def remove_item(self, request, item_id=None):
        cart = get_or_create_cart_for_request(request)
        deleted = CartItem.objects.filter(pk=item_id, cart=cart).delete()[0]
        if not deleted:
            return Response({'detail': 'Item not found'}, status=404)
        from .serializers import CartSerializer
        return Response(CartSerializer(cart).data, status=200)

    @action(detail=False, methods=['post'])
    def checkout(self, request):
        cart = get_or_create_cart_for_request(request)
        ser = CheckoutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not ser.validated_data['confirm']:
            return Response({'detail': 'Confirm required'}, status=400)

        with transaction.atomic():
            items = list(cart.items.select_related('product').select_for_update())
            if not items:
                return Response({'detail': 'Cart empty'}, status=400)

            # Validate stock
            for it in items:
                if it.product.stock < it.quantity:
                    return Response({'detail': f'Insufficient stock for {it.product.name}'}, status=400)

            # Create order
            order = Order.objects.create(
                user=cart.user if request.user.is_authenticated else None,
                total_amount=0,
                status=Order.Status.PENDING,
            )
            total = 0
            # Reserve/decrement stock and create order items
            for it in items:
                # decrement stock atomically
                Product.objects.filter(pk=it.product_id).update(stock=F('stock') - it.quantity)
                OrderItem.objects.create(
                    order=order,
                    product=it.product,
                    quantity=it.quantity,
                    unit_price=it.price_snapshot,
                )
                total += it.quantity * it.price_snapshot

            order.total_amount = total
            order.save()

            # Clear cart
            cart.items.all().delete()

        # Optionally, send notifications after commit using on_commit hook
        # transaction.on_commit(lambda: send_email(order_id=order.id))
        return Response(OrderSerializer(order).data, status=201)

class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = OrderSerializer

    def get_queryset(self):
        # return only user’s orders if authenticated; otherwise none
        if self.request.user.is_authenticated:
            return Order.objects.filter(user=self.request.user).order_by('-created_at')
        return Order.objects.none()
