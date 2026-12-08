"""Read projections for the HTTP contract. All persisted values are relational."""

PRODUCTS = """SELECT p.*, COALESCE((
    SELECT json_object_agg(k.name,s.value ORDER BY k.name)
    FROM product_specs s JOIN spec_keys k ON k.id=s.spec_id WHERE s.product_id=p.id
), '{}'::json) AS specs FROM products p"""

ORDERS = """SELECT o.*,
    (SELECT json_agg(json_build_object('id',i.product_id,'name',i.name_at_purchase,
         'price',i.unit_price,'quantity',i.quantity,'image',i.image_at_purchase) ORDER BY i.product_id)
     FROM order_items i WHERE i.order_id=o.id) AS items,
    CASE WHEN a.method='pickup' THEN json_build_object('recipient',a.recipient,'phone',a.phone,
         'pickup_point',json_build_object('id',a.point_id,'city',a.city,'full_address',a.full_address))
         ELSE json_build_object('recipient',a.recipient,'phone',a.phone,'city',a.city,'street',a.street,
         'house',a.house,'apartment',a.apartment,'postal',a.postal) END AS address,
    json_build_object('id',s.shipment_id,'delivery_id',s.delivery_id,'seq',s.seq,
         'status',s.status,'requested',s.requested,'external_id',s.external_id) AS shipment,
    COALESCE((SELECT json_object_agg(t.id,json_build_object('id',t.id,'payment_id',t.payment_id,
         'created_at',t.created_at,'status',t.status,'refund',t.refund_state,'external_id',t.external_id,
         'url',t.payment_url,'event_id',t.event_id,'confirmed_at',t.confirmed_at,'refund_id',t.refund_id)
         ORDER BY t.created_at,t.id) FROM payment_attempts t WHERE t.order_id=o.id), '{}'::json) AS attempts
    FROM orders o JOIN order_addresses a ON a.order_id=o.id JOIN shipments s ON s.order_id=o.id"""
