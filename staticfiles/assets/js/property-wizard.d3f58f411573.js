(function ($) {
   "use strict";

   // Store CKEditor instances in a global object
   const ckeditorInstances = {};

   /**
    * Validate required fields in the current step.
    * @param {string} stepSelector - The selector for the current step.
    * @returns {boolean} - Returns true if all required fields are valid, false otherwise.
    */
   function validateStep(stepSelector) {
      let isValid = true;
      const inputs = $(stepSelector).find('input[required], checkbox[required], textarea[required], select[required]');
      inputs.each(function () {
         const input = $(this);
  
          // Debug: Show each required field's name/id & current value
         console.log("DOM Element:", input.get(0)); 
         console.log(`Checking field "${input.attr('name')}" => value: "${input.val()}"`);
         
         // If there's no name, skip it
         if (!input.attr('name')) {
            return; // skip this iteration
         }
         // If it's that ck-hidden class, skip it
         if (input.hasClass('ck-hidden')) {
            return;
         }
  
          // Sync CKEditor if needed
         if (input.hasClass('ckeditor')) {
            const editorInstance = ckeditorInstances[input.attr('id')];
            if (editorInstance) {
               input.val(editorInstance.getData());
            }
         }
  
          // Now validate
         if (!input.val().trim()) {
            input.addClass('border-red-500'); 
            isValid = false;
            console.warn(`"${input.attr('name')}" is empty!`);
         } else {
            input.removeClass('border-red-500');
         }
      });

      // Check if any amenities are selected (only for Step 2)
        if (stepSelector === '.wizard-step-2') {
            const amenitiesChecked = $('input[name="property_amenities"]:checked').length > 0;
            if (!amenitiesChecked) {
                // Highlight the amenities field
                $('.feature-checkbox').addClass('border-red-500');
                isValid = false;
            } else {
                $('.feature-checkbox').removeClass('border-red-500');
            }
        }
        

      if (!isValid) {
         Swal.fire({
            title: 'Incomplete Fields',
            text: 'Please fill in all required fields before proceeding.',
            icon: 'warning',
            confirmButtonText: 'Okay',
         });
      }
  
      return isValid;
  }
  

   /**
    * Navigate between wizard steps.
    * @param {number} currentStep - Index of the current step.
    * @param {number} nextStep - Index of the next step to navigate to.
    */
   function navigateToStep(currentStep, nextStep) {
       $(`.wizard-step-${currentStep}`)
           .removeClass('d-block')
           .addClass('d-none');
       $(`.wizard-step-${nextStep}`)
           .addClass('d-block')
           .removeClass('d-none');
       $(`.step-${currentStep}`)
           .removeClass('active')
           .addClass('disabled');
       $(`.step-${nextStep}`)
           .addClass('active');
   }

   /*=====================
    Wizard Navigation with Validation
   ==========================*/

   // Step 1 to Step 2
   $(".next1").on('click', function () {
       if (validateStep('.wizard-step-1')) {
           navigateToStep(1, 2);
       }
   });

   // Step 2 to Step 3
   $(".next2").on('click', function () {
       if (validateStep('.wizard-step-2')) {
           navigateToStep(2, 3);
       }
   });

   // Step 3 to Step 4
   $(".next4").on('click', function () {

       if (validateStep('.wizard-step-3')) {
           navigateToStep(3, 4);
       }
   });

   // Previous navigation buttons
   $(".prev1").on('click', function () {
       navigateToStep(2, 1);
   });

   $(".prev2").on('click', function () {
       navigateToStep(3, 2);
   });

   $(".prev3").on('click', function () {
       navigateToStep(4, 3);
   });



   // Submit Button for Step 4
   $("#submitBtn").on('click', function (e) {
       e.preventDefault();
       if (validateStep('.wizard-step-4')) {
           Swal.fire({
               title: 'Are you sure?',
               text: 'Do you want to submit this property?',
               icon: 'warning',
               showCancelButton: true,
               confirmButtonText: 'Yes, submit it!',
               cancelButtonText: 'Cancel',
           }).then((result) => {
               if (result.isConfirmed) {
                   $('#addPropertyForm').submit();
               }
           });
       }
   });

})(jQuery);