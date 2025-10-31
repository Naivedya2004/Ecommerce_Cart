# shop/test.py
from django.test import TestCase
from rest_framework.test import APIClient
from .models import Product

class CartFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.product = Product.objects.create(
            name='Coffee', slug='coffee', price='199.00', stock=10, is_active=True
        )

    def test_add_and_checkout(self):
        # Add to cart
        r = self.client.post('/api/cart/add/', {'product_id': self.product.id, 'quantity': 2}, format='json')
        self.assertEqual(r.status_code, 200)

        # Checkout
        r = self.client.post('/api/cart/checkout/', {'confirm': True}, format='json')
        self.assertEqual(r.status_code, 201)

        # Stock reduced
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)
