import weasyprint

B = "/home/user/esp32-smart-conveyor/Project_Documentation"
weasyprint.HTML(f"{B}/build/report.html").write_pdf(f"{B}/ESP32_Smart_Conveyor_Project_Report.pdf")
weasyprint.HTML(f"{B}/build/paper.html").write_pdf(f"{B}/ESP32_Smart_Conveyor_IEEE_Paper.pdf")
