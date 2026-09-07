function printReceipt() {
    var contentElement = document.getElementById('printable-receipt-hidden');
    if (!contentElement) {
        console.error('Receipt content not found');
        return;
    }
    
    var content = contentElement.innerHTML;
    var printWindow = window.open('', '_blank', 'width=400,height=600');
    
    var printStyles = '@page { size: 80mm auto; margin: 0; }';
    printStyles += '* { margin: 0; padding: 0; box-sizing: border-box; }';
    printStyles += 'body { font-family: "Courier New", Courier, monospace; font-size: 11px; line-height: 1.4; width: 80mm; padding: 5mm; background: white; color: black; }';
    printStyles += '.header { text-align: center; border-bottom: 2px dashed #000; padding-bottom: 8px; margin-bottom: 8px; }';
    printStyles += '.header h1 { font-size: 14px; font-weight: bold; margin-bottom: 4px; }';
    printStyles += '.header p { font-size: 10px; }';
    printStyles += '.section { margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px dashed #000; }';
    printStyles += '.section-title { font-weight: bold; font-size: 10px; text-transform: uppercase; margin-bottom: 4px; text-decoration: underline; }';
    printStyles += '.row { display: flex; justify-content: space-between; margin-bottom: 2px; font-size: 10px; }';
    printStyles += '.row span:last-child { font-weight: bold; text-align: right; max-width: 50%; }';
    printStyles += '.row.total { margin-top: 6px; padding-top: 4px; border-top: 1px solid #000; font-size: 11px; }';
    printStyles += '.grand-total { background: #f0f0f0; padding: 8px 4px; margin: 8px 0; border: 2px solid #000; }';
    printStyles += '.grand-total .row { font-size: 13px; font-weight: bold; }';
    printStyles += '.footer { text-align: center; font-size: 9px; margin-top: 10px; padding-top: 8px; border-top: 2px dashed #000; }';
    printStyles += '.footer p { margin-bottom: 2px; }';
    printStyles += '@media print { body { -webkit-print-color-adjust: exact; print-color-adjust: exact; } }';
    
    printWindow.document.write('<!DOCTYPE html><html><head><title>Receipt</title>');
    printWindow.document.write('<style>' + printStyles + '</style>');
    printWindow.document.write('</head><body>');
    printWindow.document.write(content);
    printWindow.document.write('</body></html>');
    
    printWindow.document.close();
    printWindow.focus();
    
    setTimeout(function() {
        printWindow.print();
        printWindow.close();
    }, 250);
}