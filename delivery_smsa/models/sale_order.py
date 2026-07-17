# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
from odoo import _, fields, models, api
from odoo import models, _
from odoo import http
from odoo.http import request
from datetime import datetime
import requests
import json
from odoo.exceptions import UserError
import logging
_logger = logging.getLogger(__name__)

class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'
    
    apikey = fields.Char(string='API Key')
    
class SaleOrderMondialRelay(models.Model):
    _inherit = 'sale.order'
    
    delivery_ref = fields.Char(string='Delivery Ref', readonly=1)
    redboxsa_label_url = fields.Char(string='Redbox Label', readonly=1)

    def action_confirm(self):
        carrier_name = self.carrier_id.name
        if carrier_name == 'SMSA Delivery':
            total_weight = sum(
                line.product_id.weight * line.product_uom_qty
                for line in self.order_line
            )
            line_recorde = request.env['sale.order.line'].search([
            ('is_delivery', '=', True),('order_id', '=', self.id)
             ], limit=1)
            delivery_carrier = request.env['delivery.carrier'].search([
            ('name', '=', 'SMSA Delivery')], limit=1)
            apikey = delivery_carrier.apikey
            delivery_amount = line_recorde.price_unit
            partner_recorde = self.partner_id
            if not partner_recorde.phone:
                raise UserError("Please fill the phone No")
            if not partner_recorde.city:
                raise UserError("Please fill the city")
            if not partner_recorde.street:
                raise UserError("Please fill the street")
            dt_str = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            complete_url = "https://ecomapis.smsaexpress.com/api/shipment/b2c/new"
            headers = {
                "Content-Type": "application/json",
                "apikey": apikey,
            }
            params = {
                "ConsigneeAddress": {
                    "ContactName": partner_recorde.name,
                    "ContactPhoneNumber": partner_recorde.phone or partner_recorde.mobile,
                    "ContactPhoneNumber2": partner_recorde.mobile or partner_recorde.phone,
                    "Country": "SA",
                    "City": partner_recorde.city,
                    "AddressLine1": partner_recorde.street,
                },
                "ShipperAddress": {
                    "ContactName": "Establishment Hussain Abdulaziz Mahdi Alkhater for Trading",
                    "ContactPhoneNumber": "0539743332",
                    "Country": "SA",
                    "City": "Qatif",
                    "AddressLine1": "7454 Al Dhahran Al Jubail Branch Rd",
                },
                "OrderNumber": self.name,
                "DeclaredValue": delivery_amount,
                "CODAmount": 0.0,
                "Parcels": 1,
                "ShipDate": dt_str,
                "ShipmentCurrency": "SAR",
                "WaybillType": "PDF",
                "Weight": total_weight,
                "WeightUnit": "KG",
                "ContentDescription": "Shipment contents description",
                "VatPaid": True,
                "DutyPaid": False,
            }
            try:
                response = requests.post(complete_url, headers=headers, json=params)
                response.raise_for_status()
                response_data = response.json()
                awb = response_data['waybills'][0].get('awb')
                if awb:
                    self.sudo().write({'delivery_ref': awb})
                    self.send_smsa_invoice()
                return super().action_confirm()
            except Exception as e:
                _logger.error(f"SMSA Error: {e}")
                return {'error': str(e)}
            for order in self:
                for picking in order.picking_ids:
                    picking_type = picking.picking_type_id
                    if picking_type.default_location_src_id:
                        picking.location_id = picking_type.default_location_src_id.id

        else:
            res = super().action_confirm()
            # Set source location based on Operation Type
            for order in self:
                for picking in order.picking_ids:
                    picking_type = picking.picking_type_id

                    # If operation type has a default source location → use it
                    if picking_type.default_location_src_id:
                        picking.location_id = picking_type.default_location_src_id.id

            return res


    def send_smsa_invoice(self):
        dt_str = datetime.now().strftime("%d/%m/%Y")
        complete_url = "https://ecomapis.smsaexpress.com/api/invoice"
        delivery_carrier = request.env['delivery.carrier'].search([
            ('name', '=', 'SMSA Delivery')], limit=1)
        apikey = delivery_carrier.apikey
        headers = {
            "Content-Type": "application/json",
            "apikey": apikey,
        }
        item = []
        for i, line in enumerate(self.order_line, start=1):
            weight = line.product_id.weight
            if weight !=0:
                item.append({
                "sequence" : i,
                "ItemHSCode":"123456",
                "QuantityUnit" : line.product_id.uom_id.name,
                "ItemReference": "REF"+str(i),
                "ItemDescription":line.product_id.name,
                "Weight": line.product_id.weight,
                "ItemValue":line.price_unit,
                "Quantity" : int(line.product_uom_qty),
                "CountryOfOrigin": "SA"
                })
        params = {
            "AWB": self.delivery_ref,
            "Currency": "SAR",
            "WeightUnit":"KG",
            "InvoiceDate": dt_str,
            "Items":item
            }
        try:
            response = requests.post(complete_url, headers=headers, json=params)
            response.raise_for_status()
            return str(response)
        except Exception as e:
            _logger.error(f"SMSA Error: {e}")
            return {'error': str(e)}

class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def printPDF(self):
        for picking in self:
            sale_id = picking.sale_id
            carrier_name = sale_id.carrier_id.name
            if carrier_name == 'SMSA Delivery':
                delivery_carrier = request.env['delivery.carrier'].search([
                ('name', '=', 'SMSA Delivery')], limit=1)
                apikey = delivery_carrier.apikey
                sales = request.env['sale.order'].search([
                        ('id', '=', sale_id.id)
                    ])
                smsa_ref = sales.delivery_ref
                complete_url = "https://ecomapis.smsaexpress.com/api/shipment/b2c/query/"+smsa_ref
                headers = {
                    "Content-Type": "application/json",
                    "apikey": apikey
                }
                try:
                    response = requests.get(complete_url, headers=headers)
                    response.raise_for_status()
                    response_data = response.json()
                    awb = response_data['waybills'][0].get('awb')
                    awbFile = response_data['waybills'][0].get('awbFile')
                    attachment = self.env['ir.attachment'].create({
                        'name': "smsaLabel.pdf",
                        'type': 'binary',
                        'datas': awbFile,
                        'res_model': 'stock.picking',
                        'res_id': picking.id,
                        'mimetype': 'application/pdf',
                    })

                    return attachment
                    
                except requests.exceptions.RequestException as e:
                    return {'error': str(e)}
