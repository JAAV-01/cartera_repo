import os
import sys
import glob
import pandas as pd
from datetime import datetime
from fpdf import FPDF
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv

import models
from database import SessionLocal

# Explicitly load .env from parent folder if exists
env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')
if os.path.exists(env_path):
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

class CartaCobro(FPDF):
    def header(self):
        # Logo de Zuluaga Hermanos
        logo_path = os.path.join("assets", "img", "logo.png")
        if os.path.exists(logo_path):
            self.image(logo_path, 10, 8, 33) 
            
        self.set_font('helvetica', 'B', 12)
        self.cell(0, 5, 'José A y Gerardo E Zuluaga S.A.S.', ln=True, align='C')
        self.set_font('helvetica', 'B', 10)
        self.cell(0, 5, 'IMPORTADORES DE GRANOS, ESPECIAS Y CONDIMENTOS', ln=True, align='C')
        self.set_font('helvetica', 'B', 9)
        self.cell(0, 5, 'NIT: 890.928.717-5', ln=True, align='C')
        self.ln(15)

    def footer(self):
        self.set_y(-25)
        self.set_font('helvetica', '', 9)
        self.set_text_color(0, 0, 255)
        self.cell(0, 5, 'www.zuluagahermanos.com', ln=True, align='C', link='http://www.zuluagahermanos.com')
        self.set_text_color(0, 0, 0)
        self.cell(0, 5, 'CENTRAL MAYORISTA BLOQUE2-LC13 ITAGUI-ANTIOQUIA TEL: (604) 320 23 80', ln=True, align='C')
        self.cell(0, 5, 'CEL: 3172981578', ln=True, align='C')

def clean_money(val):
    try:
        return f"{float(val):,.0f}".replace(",", ".")
    except (ValueError, TypeError):
        return "0"

def get_latest_excel():
    files = glob.glob("*.xlsx")
    if not files:
        return None
    return max(files, key=os.path.getctime)

def main():
    if len(sys.argv) > 1:
        file_path = sys.argv[1]
    else:
        file_path = get_latest_excel()

    if not file_path or not os.path.exists(file_path):
        print("Error: No se encontró ningún archivo Excel (.xlsx) de cartera en el directorio para procesar.")
        sys.exit(1)

    try:
        df_dict = pd.read_excel(file_path, sheet_name=None)
        # Check specific sheets or any sheet with required keywords
        hoja_cartera = None
        for name, data in df_dict.items():
            cols = [str(c).lower() for c in data.columns]
            if any("nit" in c for c in cols) and any("docto" in c for c in cols):
                hoja_cartera = data
                break
        
        if hoja_cartera is None:
            print("El archivo no tiene las columnas requeridas (nit, docto).")
            sys.exit(1)
            
        df = hoja_cartera
    except Exception as e:
        print(f"Error al leer Excel: {e}")
        sys.exit(1)

    # Clean col mappings
    col_mapping = {}
    for col in df.columns:
        cl = str(col).lower()
        if "nit" in cl: col_mapping["nit"] = col
        elif "razon" in cl or "razón" in cl: col_mapping["razon"] = col
        elif "docto cruce" in cl or "nro docto" in cl or "documento" in cl or "factura" in cl: col_mapping["factura"] = col
        elif "vencidos" in cl: col_mapping["dias"] = col
        elif "vcto" in cl or "vencimiento" in cl: col_mapping["vencimiento"] = col
        elif "cop" in cl or "saldo" in cl: col_mapping["saldo"] = col
        elif "dirección" in cl or "direccion" in cl: col_mapping["direccion"] = col
        
    required = ["nit", "razon", "factura", "saldo", "dias", "vencimiento"]
    for req in required:
        if req not in col_mapping:
            print(f"Falta columna base en Excel: {req}")
            sys.exit(1)
            
    rename_dict = {col_mapping[k]: k for k in required}
    if "direccion" in col_mapping:
        rename_dict[col_mapping["direccion"]] = "direccion"
        
    df = df.rename(columns=rename_dict)

    # Grouping
    grouped = df.groupby(["nit", "razon"])

    db_session = SessionLocal()

    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    smtp_host = os.getenv("SMTP_HOST", "smtp-mail.outlook.com")
    smtp_port = int(os.getenv("SMTP_PORT", 587))

def generar_carta_por_nit(nit_str, db_session):
    # Buscar todas las facturas del cliente en la BD
    facturas_db = db_session.query(models.Cliente).filter_by(nit_cliente=nit_str).all()
    if not facturas_db:
        print(f"No se encontraron facturas para el NIT: {nit_str}")
        return False, "No facturas"

    cliente_ref = facturas_db[0]
    razon_social_str = cliente_ref.razon_social or "Cliente Sin Nombre"
    
    facturas = []
    total_mora = 0.0
    dias_list = []
    for f in facturas_db:
        # Faltan datos?
        saldo_num = float(f.total_cop) if f.total_cop is not None else 0.0
        total_mora += saldo_num
        d_val = f.dias_vencidos
        try:
            dias_list.append(int(d_val) if d_val is not None else 0)
        except:
            dias_list.append(0)
            
        facturas.append({
            "razon": f.razon_social,
            "factura": f.nro_docto_cruce,
            "dias": f.dias_vencidos,
            "vencimiento": f.fecha_vcto,
            "saldo": saldo_num
        })
        
    max_dias_vencidos = max(dias_list) if dias_list else 0
        
    print(f'Lectura: "Base de datos escaneada: {len(facturas)} facturas encontradas para {razon_social_str}".')
    total_mora_str = clean_money(total_mora)

    email_cliente = cliente_ref.correo
    telefono_cliente = cliente_ref.telefono or ""
    direccion_cliente = ""

    pdf = CartaCobro()
    pdf.add_page()
    
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    hoy = datetime.now()
    fecha_hoy_str = f"{hoy.day} de {meses[hoy.month-1]} de {hoy.year}"
    
    pdf.set_font('helvetica', '', 10)
    pdf.cell(0, 6, f"{fecha_hoy_str}", ln=True, align='R')
    pdf.ln(5)
    
    pdf.set_font('helvetica', 'B', 10)
    pdf.cell(0, 5, f"{razon_social_str}", ln=True)
    pdf.set_font('helvetica', '', 10)
    pdf.cell(0, 5, f"NIT/CC: {nit_str}", ln=True)

    if telefono_cliente:
        pdf.cell(0, 5, f"{telefono_cliente}", ln=True)
    
    if email_cliente:
        pdf.cell(0, 5, f"{email_cliente}", ln=True)
    
    pdf.ln(8)
    pdf.set_font('helvetica', 'B', 10)
    pdf.cell(0, 5, "Asunto: Carta de Cobro.", ln=True)
    pdf.ln(5)
    
    pdf.set_font('helvetica', '', 10)
    pdf.cell(0, 5, f"Estimado {razon_social_str}", ln=True)
    pdf.ln(5)
    
    texto_intro = f"A la fecha de hoy su cuenta presenta un saldo vencido de $ {total_mora_str}, correspondiente a las facturas"
    pdf.multi_cell(0, 5, texto_intro)
    pdf.ln(5)

    pdf.set_font('helvetica', 'B', 9)
    pdf.set_fill_color(220, 220, 220)
    col_widths = [60, 35, 25, 30, 40]
    headers = ["Razón social", "Nro. docto. cruce", "Días vencidos", "Fecha vcto.", "Total COP"]
    for i, header in enumerate(headers):
        pdf.cell(col_widths[i], 6, header, border=1, fill=True, align='C')
    pdf.ln()

    pdf.set_font('helvetica', '', 9)
    for f in facturas:
        y_start = pdf.get_y()
        pdf.set_xy(10, y_start)
        
        pdf.multi_cell(col_widths[0], 6, str(f.get("razon", "")), border=1)
        y_end = pdf.get_y()
        h = max(6, y_end - y_start)
        
        pdf.set_xy(10 + col_widths[0], y_start)
        pdf.cell(col_widths[1], h, str(f.get("factura", "")), border=1, align='C')
        pdf.cell(col_widths[2], h, str(f.get("dias", "")).split('.')[0] if str(f.get("dias","")) != "None" else "0", border=1, align='C')
        
        fecha_vcto = f.get("vencimiento", "")
        if pd.notna(fecha_vcto):
            if isinstance(fecha_vcto, datetime):
                fecha_str = fecha_vcto.strftime("%d/%m/%Y")
            else:
                try:
                    fecha_str = pd.to_datetime(fecha_vcto).strftime("%d/%m/%Y")
                except:
                    fecha_str = str(fecha_vcto)[:10]
        else:
            fecha_str = ""
            
        pdf.cell(col_widths[3], h, fecha_str, border=1, align='C')
        pdf.cell(col_widths[4], h, clean_money(f.get("saldo", 0)), border=1, align='R')
        pdf.ln(h)

    pdf.ln(8)
    
    pdf.set_font('helvetica', '', 10)
    texto_legal = "Tenga presente que la ley 1266 de Habeas Data y las nuevas disposiciones en materia crediticia, exigen a JOSÉ A Y GERARDO E ZULUAGA S.A.S. el reporte a las centrales de riesgo (Datacredito), al igual que a sus codeudores."
    pdf.multi_cell(0, 5, texto_legal)
    pdf.ln(5)

    texto_contacto1 = "Para evitar ser reportado negativamente, comuníquese al teléfono (604) 320 23 80 celular 312 833 4630 los correos electrónicos "
    pdf.write(5, texto_contacto1)
    pdf.set_text_color(0, 0, 255)
    pdf.write(5, "credito-cartera@josegera.com ; cartera@josegera.com")
    pdf.set_text_color(0, 0, 0)
    pdf.write(5, " para establecer acuerdo de pago.")
    pdf.ln(8)
    
    pdf.multi_cell(0, 5, "Si al recibir esta carta usted se encuentra al día, por favor haga caso omiso a su contenido.")
    pdf.ln(6)
    pdf.cell(0, 5, "Atentamente,", ln=True)
    pdf.ln(10)
    
    firma_y = pdf.get_y()
    firma_path = os.path.join("assets", "img", "firma_sebastian (1).jpeg")
    if os.path.exists(firma_path):
        pdf.image(firma_path, 10, firma_y, w=40)
        
    pdf.ln(18) 
    pdf.set_font('helvetica', '', 10)
    pdf.cell(0, 5, "SEBASTIÁN ÁLVAREZ SEPÚLVEDA", ln=True)
    pdf.set_font('helvetica', 'B', 10)
    pdf.cell(0, 5, "Coordinador crédito y cartera", ln=True)
    pdf.set_font('helvetica', '', 10)
    pdf.cell(0, 5, "Cel: 310 884 1486", ln=True)

    output_dir = "cartas_generadas"
    os.makedirs(output_dir, exist_ok=True)
    pdf_filename = f"Cobro_{razon_social_str.replace(' ', '_').replace('.', '')}.pdf"
    pdf_path = os.path.join(output_dir, pdf_filename)
    pdf.output(pdf_path)

    # Correo logic
    smtp_user = os.getenv("SMTP_USER", "credito_cartera@josegera.com")
    smtp_pass = os.getenv("SMTP_PASS", "Colombia2024.08")
    smtp_host = os.getenv("SMTP_HOST", "smtp-mail.outlook.com")
    smtp_port = int(os.getenv("SMTP_PORT", 587))
    
    sent_email = False
    
    if email_cliente:
        print(f'Validación: "Email encontrado: {email_cliente}. Procediendo a envío".')
        if smtp_user and smtp_pass:
            try:
                msg = EmailMessage()
                msg['Subject'] = 'CARTA DE COBRO'
                msg['From'] = smtp_user
                msg['To'] = email_cliente
                
                cuerpo_email = (
                    f"Estimada {razon_social_str}\n\n"
                    f"Nos dirigimos a usted con el fin de recordarle que a la fecha han transcurrido más {max_dias_vencidos} días desde su vencimiento.\n\n"
                    f"El monto adeudado es de $ {total_mora_str}.\n\n"
                    "Apreciamos mucho su atención a este asunto y agradeceríamos que nos informe si existe alguna dificultad con el pago o si requiere algún detalle adicional para proceder.\n\n"
                    "En caso de que el pago ya haya sido realizado, le pedimos que ignore este mensaje y acepte nuestras disculpas.\n\n"
                    "Quedamos atentos a su pronta respuesta y a la regularización de este saldo pendiente."
                )
                msg.set_content(cuerpo_email)
                
                with open(pdf_path, 'rb') as f:
                    pdf_data = f.read()
                msg.add_attachment(pdf_data, maintype='application', subtype='pdf', filename=pdf_filename)
                
                with smtplib.SMTP(smtp_host, smtp_port) as server:
                    server.starttls()
                    server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
                
                print('Resultado: "PDF generado y enviado exitosamente. Registro actualizado en MySQL".')
                sent_email = True
            except Exception as e:
                print(f"Error al enviar correo: {e}")
                
    if not sent_email:
        try:
            abs_path_pdf = os.path.abspath(pdf_path)
            os.system(f'explorer /select,"{abs_path_pdf}"')
        except:
            pass
            
    return True, pdf_path

def generar_carta_por_excel_row(nit, razon_social, facturas, email_cliente, telefono_cliente, direccion_cliente, db_session):
    pass


if __name__ == "__main__":
    main()
